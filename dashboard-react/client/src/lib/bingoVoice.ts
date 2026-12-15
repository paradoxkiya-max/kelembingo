export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;
export const BINGO_CALL_INTERVAL_MS = 5_000;

const AUDIO_CLIP_TIMEOUT_MS = 4_000;
const CLIP_RETRY_DELAY_MS = 120;
// A failed clip is only retried when it failed quickly; retrying a clip that
// played for seconds would restart audible speech.
const FAST_FAILURE_MS = 1_000;
// Keep this much room between a retried clip and the next call's slot.
const RETRY_HEADROOM_MS = 620;

// 0.1 s of silence. Playing it inside a user gesture is what lets mobile
// WebViews start the real clips later.
const SILENT_WAV =
  "data:audio/wav;base64,UklGRkQDAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YSADAACAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICA=";

export type BingoLetter = (typeof BINGO_LETTERS)[number];

export function getBingoLetter(number: number): BingoLetter {
  if (!Number.isInteger(number) || number < 1 || number > BINGO_NUMBER_COUNT) {
    throw new RangeError(`Bingo number must be an integer from 1 to 75; received ${number}`);
  }
  return BINGO_LETTERS[Math.floor((number - 1) / 15)];
}

/**
 * The one prerecorded announcement for a call, from the sounds folder:
 * /sounds/B1.mp3 … /sounds/O75.mp3. Each clip already says both the
 * column letter and the number, so nothing is played twice.
 */
export function bingoCallAudioPath(number: number): string {
  return `/sounds/${getBingoLetter(number)}${number}.mp3`;
}

/** The win jingle, from the same sounds folder. */
export function bingoWinAudioPath(): string {
  return "/sounds/bingowin.mp3";
}

type ClipKind = "call" | "win";

interface QueuedClip {
  path: string;
  kind: ClipKind;
  generation: number;
  dropped: boolean;
  resolve: () => void;
}

/**
 * Plays the prerecorded caller voice, strictly on the call cadence.
 *
 * The server calls one number every five seconds. This player keeps starts on
 * that grid: a call never begins before its slot, a clip still playing when
 * its successor's slot arrives is cut, and a backlog is never replayed - the
 * newest call supersedes any that are still waiting, so the voice always
 * announces the number the board is showing instead of drifting behind it.
 */
export class BingoVoicePlayer {
  private readonly audioCache = new Map<string, HTMLAudioElement>();
  private pending: QueuedClip[] = [];
  private idleResolvers: (() => void)[] = [];
  private pumping = false;
  private activeAudio: HTMLAudioElement | null = null;
  private finishActive: (() => void) | null = null;
  private generation = 0;
  // Epoch ms of the next free call slot; 0 means "not anchored yet".
  private nextSlotAt = 0;
  private waitingForSlot = false;
  private winRequested = false;
  private unlocked = false;
  private unlockAudio: HTMLAudioElement | null = null;

  constructor(private readonly callIntervalMs = BINGO_CALL_INTERVAL_MS) {}

  enqueueNumber(number: number): Promise<void> {
    return this.enqueue(bingoCallAudioPath(number), "call");
  }

  /** Play the win jingle as soon as the call that is playing finishes. */
  playWin(): Promise<void> {
    return this.enqueue(bingoWinAudioPath(), "win");
  }

  /**
   * Call from a user gesture before the first call. Mobile WebViews refuse
   * media that was never started inside a gesture; this silent clip is that
   * first start. Safe to call repeatedly.
   */
  unlock(): void {
    if (this.unlocked || typeof Audio === "undefined") return;
    this.unlocked = true;
    // Keep a reference: a collected element can cancel the unlock.
    this.unlockAudio = new Audio(SILENT_WAV);
    void this.unlockAudio.play().catch(() => {
      this.unlocked = false;
      this.unlockAudio = null;
    });
  }

  whenIdle(): Promise<void> {
    if (!this.pumping && this.pending.length === 0) return Promise.resolve();
    return new Promise((resolve) => this.idleResolvers.push(resolve));
  }

  stop(): void {
    this.generation += 1;
    this.nextSlotAt = 0;
    this.waitingForSlot = false;
    this.winRequested = false;
    const waiting = this.pending;
    this.pending = [];
    for (const clip of waiting) clip.resolve();
    this.finishActive?.();
    this.activeAudio?.pause();
    if (this.activeAudio) this.activeAudio.currentTime = 0;
    this.activeAudio = null;
    this.finishActive = null;
  }

  private enqueue(path: string, kind: ClipKind): Promise<void> {
    const generation = this.generation;
    // Start the fetch now; playback still waits for its slot.
    if (typeof Audio !== "undefined") this.getAudio(path);
    if (kind === "win") {
      // The round is over: keep only the newest waiting call (the winning
      // number is the last one) and stop holding calls for their slot.
      this.winRequested = true;
      const calls = this.pending.filter((clip) => clip.kind === "call");
      const newestCall = calls[calls.length - 1];
      for (const waiting of this.pending) {
        if (waiting !== newestCall) waiting.dropped = true;
      }
      if (this.waitingForSlot) this.finishActive?.();
    } else {
      // Anything still waiting is already stale: the newest call supersedes
      // the older ones so the voice follows the board.
      for (const waiting of this.pending) {
        if (waiting.kind === "call") waiting.dropped = true;
      }
    }
    return new Promise((resolve) => {
      this.pending.push({ path, kind, generation, dropped: false, resolve });
      void this.pump();
    });
  }

  private async pump(): Promise<void> {
    if (this.pumping) return;
    this.pumping = true;
    try {
      while (this.pending.length) {
        const clip = this.pending.shift()!;
        if (clip.dropped || clip.generation !== this.generation) {
          clip.resolve();
          continue;
        }

        let deadline: number | undefined;
        if (clip.kind === "call") {
          const now = Date.now();
          // More than one interval late means the process stalled (tab
          // suspended, socket gap). Re-anchor to now instead of bursting
          // through the backlog to catch up.
          if (this.nextSlotAt && now > this.nextSlotAt + this.callIntervalMs) {
            this.nextSlotAt = now;
          }
          const startAt = Math.max(now, this.nextSlotAt);
          // Once a win is queued the cadence is irrelevant: announce the last
          // call at once so the round can end.
          if (startAt > now && !this.winRequested) {
            // A win wakes this wait instead of leaving the last call behind.
            this.waitingForSlot = true;
            await this.wait(startAt - now, clip.generation);
            this.waitingForSlot = false;
          }
          if (clip.generation !== this.generation) {
            clip.resolve();
            continue;
          }
          // Anchor from the real start, not the planned one: after a win wake
          // the clip starts early and the grid must follow it.
          this.nextSlotAt = this.winRequested ? 0 : Date.now() + this.callIntervalMs;
          // A zero interval means "no cadence" (tests): there is no slot to
          // protect, so the clip gets its full timeout instead of a deadline
          // that has already passed.
          deadline = this.callIntervalMs > 0 && !this.winRequested ? this.nextSlotAt : undefined;
        }

        await this.playClipWithRetry(clip.path, clip.generation, deadline);
        if (clip.kind === "win") this.winRequested = false;
        clip.resolve();
      }
    } finally {
      this.pumping = false;
      if (this.pending.length === 0) {
        const waiting = this.idleResolvers;
        this.idleResolvers = [];
        for (const resolve of waiting) resolve();
      }
    }
  }

  private getAudio(path: string): HTMLAudioElement {
    let audio = this.audioCache.get(path);
    if (!audio) {
      audio = new Audio(path);
      audio.preload = "auto";
      audio.load();
      this.audioCache.set(path, audio);
    }
    return audio;
  }

  private async playClipWithRetry(
    path: string,
    generation: number,
    deadline?: number,
  ): Promise<boolean> {
    const startedAt = Date.now();
    const played = await this.playClip(path, generation, deadline);
    if (played || generation !== this.generation || typeof Audio === "undefined" || typeof window === "undefined") {
      return played;
    }
    // Retrying a clip that already ran for seconds would restart audible
    // speech; only quick failures get a second attempt.
    if (Date.now() - startedAt > FAST_FAILURE_MS) return false;
    if (deadline !== undefined && deadline - Date.now() < CLIP_RETRY_DELAY_MS + RETRY_HEADROOM_MS) {
      return false;
    }

    // A fresh element forces mobile WebViews to retry transient media/decode failures.
    this.audioCache.delete(path);
    await this.wait(CLIP_RETRY_DELAY_MS, generation);
    if (generation !== this.generation) return false;
    return this.playClip(path, generation, deadline);
  }

  /** Returns false if the browser rejects, errors, stalls, or runs out of slot. */
  private playClip(path: string, generation: number, deadline?: number): Promise<boolean> {
    if (typeof Audio === "undefined" || typeof window === "undefined" || generation !== this.generation) {
      return Promise.resolve(false);
    }
    const audio = this.getAudio(path);
    audio.pause();
    audio.currentTime = 0;
    this.activeAudio = audio;

    return new Promise((resolve) => {
      let finished = false;
      let timeout: number | undefined;
      const finish = (played: boolean) => {
        if (finished) return;
        finished = true;
        if (timeout !== undefined) window.clearTimeout(timeout);
        audio.removeEventListener("ended", onEnded);
        audio.removeEventListener("error", onError);
        if (!played) {
          try {
            audio.pause();
            audio.currentTime = 0;
          } catch {
            // Some WebViews reject currentTime resets before metadata is ready.
          }
        }
        if (this.finishActive === cancel) this.finishActive = null;
        if (this.activeAudio === audio) this.activeAudio = null;
        resolve(played);
      };
      const onEnded = () => finish(true);
      const onError = () => finish(false);
      const cancel = () => finish(false);
      this.finishActive = cancel;
      audio.addEventListener("ended", onEnded, { once: true });
      audio.addEventListener("error", onError, { once: true });

      // The clip may never cross into the next call's slot.
      const budget = deadline === undefined
        ? AUDIO_CLIP_TIMEOUT_MS
        : Math.min(AUDIO_CLIP_TIMEOUT_MS, deadline - Date.now() - 100);
      if (budget <= 0) {
        finish(false);
        return;
      }
      timeout = window.setTimeout(() => finish(false), budget);
      try {
        void audio.play().catch(() => finish(false));
      } catch {
        finish(false);
      }
    });
  }

  private wait(durationMs: number, generation: number): Promise<void> {
    if (generation !== this.generation) return Promise.resolve();
    return new Promise((resolve) => {
      const timer = window.setTimeout(() => {
        if (this.finishActive === finish) this.finishActive = null;
        resolve();
      }, durationMs);
      const finish = () => {
        window.clearTimeout(timer);
        resolve();
      };
      this.finishActive = finish;
    });
  }
}
