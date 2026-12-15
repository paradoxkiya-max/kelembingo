export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;
export const BINGO_CALL_INTERVAL_MS = 5_000;
export const BETWEEN_CALLS_GAP_MS = 250;

const AUDIO_CLIP_TIMEOUT_MS = 4_000;
const CLIP_RETRY_DELAY_MS = 120;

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

/** Plays the prerecorded caller voice: one complete announcement per number. */
export class BingoVoicePlayer {
  private readonly audioCache = new Map<string, HTMLAudioElement>();
  private queue: Promise<void> = Promise.resolve();
  private activeAudio: HTMLAudioElement | null = null;
  private finishActive: (() => void) | null = null;
  private generation = 0;
  private lastCallStartedAt = 0;

  constructor(private readonly callIntervalMs = BINGO_CALL_INTERVAL_MS) {}

  enqueueNumber(number: number): Promise<void> {
    const path = bingoCallAudioPath(number);
    const generation = this.generation;
    // Start the fetch now; playback still waits for the call cadence.
    if (typeof Audio !== "undefined") this.getAudio(path);
    this.queue = this.queue
      .then(async () => {
        if (generation !== this.generation) return;
        const waitForCadence = this.lastCallStartedAt + this.callIntervalMs - Date.now();
        if (waitForCadence > 0) await this.wait(waitForCadence, generation);
        if (generation !== this.generation) return;
        this.lastCallStartedAt = Date.now();
        await this.playClipWithRetry(path, generation);
        if (generation !== this.generation) return;
        await this.wait(BETWEEN_CALLS_GAP_MS, generation);
      })
      .catch(() => undefined);
    return this.queue;
  }

  /** Play the win jingle after any call that is still being announced. */
  playWin(): Promise<void> {
    const generation = this.generation;
    this.queue = this.queue
      .then(async () => {
        if (generation !== this.generation) return;
        await this.playClip(bingoWinAudioPath(), generation);
      })
      .catch(() => undefined);
    return this.queue;
  }

  whenIdle(): Promise<void> {
    return this.queue;
  }

  stop(): void {
    this.generation += 1;
    this.lastCallStartedAt = 0;
    this.finishActive?.();
    this.activeAudio?.pause();
    if (this.activeAudio) this.activeAudio.currentTime = 0;
    this.activeAudio = null;
    this.finishActive = null;
    this.queue = Promise.resolve();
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
    const played = await this.playClip(path, generation);
    if (played || generation !== this.generation || typeof Audio === "undefined" || typeof window === "undefined") {
      return played;
    }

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
