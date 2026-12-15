export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;

const AUDIO_CLIP_TIMEOUT_MS = 4_000;
const CLIP_RETRY_DELAY_MS = 120;
// A failed clip is only retried when it failed quickly; retrying a clip that
// played for seconds would restart audible speech.
const FAST_FAILURE_MS = 1_000;

// 0.1 s of silence. Playing it inside a user gesture is what lets mobile
// WebViews start the real clips later.
const SILENT_WAV =
  "data:audio/wav;base64,UklGRkQDAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YSADAACAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICA=";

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
 * Plays the prerecorded caller voice: one complete announcement per call.
 *
 * Calls are played strictly one after another - a clip always runs to its end
 * (or its stall timeout) before the next starts, so nothing overlaps and
 * nothing is skipped, even when several numbers arrive together. The server
 * calls one number every five seconds and each clip is under two seconds, so
 * in normal play every announcement finishes well before the next call.
 */
export class BingoVoicePlayer {
  private readonly audioCache = new Map<string, HTMLAudioElement>();
  private pending: QueuedClip[] = [];
  private idleResolvers: (() => void)[] = [];
  private pumping = false;
  private activeAudio: HTMLAudioElement | null = null;
  private finishActive: (() => void) | null = null;
  private generation = 0;
  private unlocked = false;
  private unlocking = false;
  private unlockAudio: HTMLAudioElement | null = null;
  private preloadRequested = new Set<string>();
  private preloadQueue: string[] = [];
  private preloading = false;

  enqueueNumber(number: number): Promise<void> {
    return this.enqueue(bingoCallAudioPath(number), "call");
  }

  /**
   * Download every clip into the browser's HTTP cache ahead of time, so a
   * call never spends its five-second window on the network. This is the same
   * mechanism images use: the bytes are fetched once and reused by the audio
   * element when the number is called. Safe to call from several screens.
   */
  preloadAll(): void {
    for (let number = 1; number <= BINGO_NUMBER_COUNT; number += 1) {
      this.queuePreload(bingoCallAudioPath(number));
    }
    this.queuePreload(bingoWinAudioPath());
  }

  private queuePreload(path: string): void {
    if (this.preloadRequested.has(path)) return;
    this.preloadRequested.add(path);
    this.preloadQueue.push(path);
    void this.pumpPreload();
  }

  private async pumpPreload(): Promise<void> {
    if (this.preloading || typeof fetch !== "function") return;
    this.preloading = true;
    try {
      // One at a time: warming must never compete with the round's own requests.
      while (this.preloadQueue.length) {
        const path = this.preloadQueue.shift()!;
        try {
          const response = await fetch(path, { cache: "force-cache" });
          if (!response.ok) this.preloadRequested.delete(path);
        } catch {
          // A missing clip is reported when it is played; never break the game.
          this.preloadRequested.delete(path);
        }
      }
    } finally {
      this.preloading = false;
    }
  }

  /** Play the win jingle after the calls that are already queued. */
  playWin(): Promise<void> {
    return this.enqueue(bingoWinAudioPath(), "win");
  }

  /**
   * Call from a user gesture before the first call. Mobile WebViews refuse
   * media that was never started inside a gesture; this silent clip is that
   * first start. Safe to call repeatedly - it retries until it succeeds.
   */
  unlock(): void {
    if (this.unlocked || this.unlocking || typeof Audio === "undefined") return;
    this.unlocking = true;
    // Keep a reference: a collected element can cancel the unlock.
    this.unlockAudio = new Audio(SILENT_WAV);
    void this.unlockAudio.play()
      .then(() => {
        this.unlocked = true;
        this.unlocking = false;
      })
      .catch(() => {
        // A gesture that still gets blocked must not end the attempts.
        this.unlocking = false;
        this.unlockAudio = null;
      });
  }

  whenIdle(): Promise<void> {
    if (!this.pumping && this.pending.length === 0) return Promise.resolve();
    return new Promise((resolve) => this.idleResolvers.push(resolve));
  }

  stop(): void {
    this.generation += 1;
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
    // Start the fetch now; playback waits for the queue.
    if (typeof Audio !== "undefined") this.getAudio(path);
    if (kind === "win") {
      // The round is over: keep only the newest waiting call (the winning
      // number is the last one) so the jingle follows it promptly. Older
      // calls would already be stale by the time they played.
      const calls = this.pending.filter((clip) => clip.kind === "call");
      const newestCall = calls[calls.length - 1];
      for (const waiting of this.pending) {
        if (waiting !== newestCall) waiting.dropped = true;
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
        await this.playClipWithRetry(clip.path, clip.generation);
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

  private async playClipWithRetry(path: string, generation: number): Promise<boolean> {
    const startedAt = Date.now();
    const played = await this.playClip(path, generation);
    if (played || generation !== this.generation || typeof Audio === "undefined" || typeof window === "undefined") {
      return played;
    }
    // Retrying a clip that already ran for seconds would restart audible
    // speech; only quick failures get a second attempt.
    if (Date.now() - startedAt > FAST_FAILURE_MS) return false;

    // A fresh element forces mobile WebViews to retry transient media/decode failures.
    this.audioCache.delete(path);
    await this.wait(CLIP_RETRY_DELAY_MS, generation);
    if (generation !== this.generation) return false;
    return this.playClip(path, generation);
  }

  /** Returns false if the browser rejects, errors, or stalls on a clip. */
  private playClip(path: string, generation: number): Promise<boolean> {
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
      timeout = window.setTimeout(() => finish(false), AUDIO_CLIP_TIMEOUT_MS);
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

/**
 * One caller for the whole app: the selection screen warms the clips and the
 * game screen plays them without downloading again.
 */
export const callerVoice = new BingoVoicePlayer();
