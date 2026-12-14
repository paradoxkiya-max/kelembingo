export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;
export const BINGO_CALL_INTERVAL_MS = 5_000;
export const LETTER_NUMBER_GAP_MS = 550;
export const BETWEEN_CALLS_GAP_MS = 250;

const AUDIO_CLIP_TIMEOUT_MS = 4_000;
const LETTER_RETRY_DELAY_MS = 120;

export type BingoLetter = (typeof BINGO_LETTERS)[number];

export function getBingoLetter(number: number): BingoLetter {
  if (!Number.isInteger(number) || number < 1 || number > BINGO_NUMBER_COUNT) {
    throw new RangeError(`Bingo number must be an integer from 1 to 75; received ${number}`);
  }
  return BINGO_LETTERS[Math.floor((number - 1) / 15)];
}

export function bingoLetterAudioPath(letter: BingoLetter): string {
  return `/audio/bingo-caller/letters/${letter}.mp3`;
}

export function bingoNumberAudioPath(number: number): string {
  getBingoLetter(number);
  return `/audio/bingo-caller/numbers/${String(number).padStart(3, "0")}.mp3`;
}

const REFERENCE_CALL_FILES: Partial<Record<number, string>> = {
  1: "B1",
  16: "I16",
  31: "N31",
  46: "G46",
  61: "O61",
};

export function bingoReferenceAudioPath(number: number): string | null {
  getBingoLetter(number);
  const clip = REFERENCE_CALL_FILES[number];
  return clip ? `/audio/bingo-caller/reference/${clip}.mp3` : null;
}

/** Plays only the prerecorded caller voice: one column letter, then its number. */
export class BingoVoicePlayer {
  private readonly audioCache = new Map<string, HTMLAudioElement>();
  private queue: Promise<void> = Promise.resolve();
  private activeAudio: HTMLAudioElement | null = null;
  private finishActive: (() => void) | null = null;
  private generation = 0;
  private lastCallStartedAt = 0;

  constructor(private readonly callIntervalMs = BINGO_CALL_INTERVAL_MS) {}

  preload(): void {
    if (typeof Audio === "undefined") return;
    for (const letter of BINGO_LETTERS) this.getAudio(bingoLetterAudioPath(letter));
  }

  enqueueNumber(number: number): Promise<void> {
    const letter = getBingoLetter(number);
    const numberPath = bingoNumberAudioPath(number);
    const referencePath = bingoReferenceAudioPath(number);
    const generation = this.generation;
    if (typeof Audio !== "undefined") this.getAudio(referencePath || numberPath);
    this.queue = this.queue
      .then(async () => {
        if (generation !== this.generation) return;
        const waitForCadence = this.lastCallStartedAt + this.callIntervalMs - Date.now();
        if (waitForCadence > 0) await this.wait(waitForCadence, generation);
        if (generation !== this.generation) return;
        this.lastCallStartedAt = Date.now();
        if (referencePath) {
          const referencePlayed = await this.playClip(referencePath, generation);
          if (generation !== this.generation) return;
          if (referencePlayed) {
            await this.wait(BETWEEN_CALLS_GAP_MS, generation);
            return;
          }
        }
        await this.playLetterClip(bingoLetterAudioPath(letter), generation);
        if (generation !== this.generation) return;
        await this.wait(LETTER_NUMBER_GAP_MS, generation);
        if (generation !== this.generation) return;
        await this.playClip(numberPath, generation);
        if (generation !== this.generation) return;
        await this.wait(BETWEEN_CALLS_GAP_MS, generation);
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

  private async playLetterClip(path: string, generation: number): Promise<boolean> {
    const played = await this.playClip(path, generation);
    if (played || generation !== this.generation || typeof Audio === "undefined" || typeof window === "undefined") {
      return played;
    }

    // A fresh element forces mobile WebViews to retry transient media/decode failures.
    this.audioCache.delete(path);
    await this.wait(LETTER_RETRY_DELAY_MS, generation);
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
