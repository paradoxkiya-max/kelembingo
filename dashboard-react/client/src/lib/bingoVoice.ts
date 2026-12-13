export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;
export const BINGO_CALL_INTERVAL_MS = 5_000;
export const LETTER_NUMBER_GAP_MS = 550;
export const BETWEEN_CALLS_GAP_MS = 250;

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

/** Plays one English column letter, a deliberate pause, then its Amharic number. */
export class BingoVoicePlayer {
  private readonly audioCache = new Map<string, HTMLAudioElement>();
  private queue: Promise<void> = Promise.resolve();
  private activeAudio: HTMLAudioElement | null = null;
  private finishActive: (() => void) | null = null;
  private generation = 0;

  preload(): void {
    if (typeof Audio === "undefined") return;
    for (const letter of BINGO_LETTERS) this.getAudio(bingoLetterAudioPath(letter));
  }

  enqueueNumber(number: number): Promise<void> {
    const letter = getBingoLetter(number);
    const numberPath = bingoNumberAudioPath(number);
    const generation = this.generation;
    if (typeof Audio !== "undefined") this.getAudio(numberPath);
    this.queue = this.queue
      .then(async () => {
        if (generation !== this.generation) return;
        await this.playClip(bingoLetterAudioPath(letter), generation);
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

  stop(): void {
    this.generation += 1;
    this.activeAudio?.pause();
    if (this.activeAudio) this.activeAudio.currentTime = 0;
    this.finishActive?.();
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

  private playClip(path: string, generation: number): Promise<void> {
    if (typeof Audio === "undefined" || generation !== this.generation) return Promise.resolve();
    const audio = this.getAudio(path);
    audio.pause();
    audio.currentTime = 0;
    this.activeAudio = audio;

    return new Promise((resolve) => {
      let finished = false;
      const finish = () => {
        if (finished) return;
        finished = true;
        audio.removeEventListener("ended", finish);
        audio.removeEventListener("error", finish);
        if (this.finishActive === finish) this.finishActive = null;
        if (this.activeAudio === audio) this.activeAudio = null;
        resolve();
      };
      this.finishActive = finish;
      audio.addEventListener("ended", finish, { once: true });
      audio.addEventListener("error", finish, { once: true });
      void audio.play().catch(finish);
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
