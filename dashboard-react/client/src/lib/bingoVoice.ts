import { Howl, Howler } from "howler";

export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;

// Give slow mobile-data requests time to load before abandoning a clip.
const STALL_TIMEOUT_MS = 15_000;
const PRELOAD_CONCURRENCY = 4;
// Silent clip: playing it inside a gesture activates the audio context.
const SILENT_MP3 =
  "data:audio/mp3;base64,//uQxAAAAAAAAAAAAAAAAAAAAAAAWGluZwAAAA8AAAACAAACcQCAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICA//////////////////////////////////////////////////////////////////8AAAA8TEFNRTMuOThyAc0AAAAAAAAAABSAJAJAQgAAgAAAA8AAB+0BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA//uQxAAAAANIAAAAAgAAAAA";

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
  kind: ClipKind;
  number?: number;
  generation: number;
  resolve: () => void;
}

/**
 * Plays the prerecorded caller voice, one complete announcement at a time.
 *
 * Built on Howler like the reference project: the clips are decoded once into
 * memory (preloaded while the player is still choosing cards), the win jingle
 * is ready from the start, and the audio context is unlocked on the first
 * gesture. Calls play sequentially; the queue does not discard calls that
 * arrive while a clip is loading or playing.
 */
export class BingoVoicePlayer {
  private readonly clips = new Map<string, Howl>();
  private readonly winClip: Howl;
  private pending: QueuedClip[] = [];
  private idleResolvers: (() => void)[] = [];
  private pumping = false;
  private active: Howl | null = null;
  private activeId: number | null = null;
  private activeFinish: (() => void) | null = null;
  private generation = 0;
  private unlocked = false;
  private unlocking = false;
  private preloadTask: Promise<void> | null = null;

  constructor() {
    this.winClip = new Howl({
      src: [bingoWinAudioPath()],
      preload: true,
      volume: 0.9,
    });
  }

  /**
   * Load call clips during selection with bounded network concurrency.
   */
  preloadAll(): Promise<void> {
    if (this.preloadTask) return this.preloadTask;
    const numbers = Array.from({ length: BINGO_NUMBER_COUNT }, (_, index) => index + 1);
    let cursor = 0;
    this.preloadTask = Promise.all(
      Array.from({ length: PRELOAD_CONCURRENCY }, async () => {
        while (cursor < numbers.length) {
          const number = numbers[cursor++];
          await this.loadClip(this.clipFor(number));
        }
      }),
    ).then(() => undefined).finally(() => {
      this.preloadTask = null;
    });
    return this.preloadTask;
  }

  enqueueNumber(number: number): Promise<void> {
    return this.enqueue("call", number);
  }

  /** Play the win jingle after the calls that are already queued. */
  playWin(): Promise<void> {
    return this.enqueue("win");
  }

  /**
   * Call from a user gesture before the first call. WebViews refuse audio
   * that was never started inside a gesture; resuming the context and playing
   * a silent clip is the activation they accept. Safe to call repeatedly: it
   * only counts as unlocked once the clip actually starts.
   */
  unlock(): void {
    if (this.unlocked || this.unlocking) return;
    this.unlocking = true;
    try {
      if (Howler.ctx && Howler.ctx.state !== "running") void Howler.ctx.resume();
      const silent = new Howl({
        src: [SILENT_MP3],
        volume: 0,
        preload: true,
        onplay: () => {
          this.unlocked = true;
          this.unlocking = false;
        },
        onplayerror: () => {
          // A blocked gesture must not end the attempts.
          this.unlocking = false;
        },
      });
      silent.play();
    } catch {
      this.unlocking = false;
      // Audio stays optional; the game never depends on it.
    }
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
    // Settle the playing clip now: a stopped Howl never fires "end", and the
    // queue must not wait for its stall timeout.
    this.activeFinish?.();
    if (this.active && this.activeId !== null) {
      try {
        this.active.stop(this.activeId);
      } catch {
        // Already stopped or never started.
      }
    }
    this.active = null;
    this.activeId = null;
  }

  private clipFor(number: number): Howl {
    const path = bingoCallAudioPath(number);
    let clip = this.clips.get(path);
    if (!clip) {
      clip = new Howl({
        src: [path],
        preload: false,
        volume: 0.8,
        // A broken file is retried next time instead of staying cached.
        onloaderror: () => this.clips.delete(path),
      });
      this.clips.set(path, clip);
    }
    return clip;
  }

  private loadClip(sound: Howl): Promise<void> {
    if (sound.state() === "loaded") return Promise.resolve();
    return new Promise((resolve) => {
      let settled = false;
      let timeout: number;
      const finish = () => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timeout);
        sound.off("load", finish);
        sound.off("loaderror", finish);
        resolve();
      };
      timeout = window.setTimeout(finish, STALL_TIMEOUT_MS);
      sound.once("load", finish);
      sound.once("loaderror", finish);
      sound.load();
    });
  }

  private enqueue(kind: ClipKind, number?: number): Promise<void> {
    const generation = this.generation;
    if (kind === "call" && number !== undefined) this.clipFor(number);
    return new Promise((resolve) => {
      this.pending.push({ kind, number, generation, resolve });
      void this.pump();
    });
  }

  private async pump(): Promise<void> {
    if (this.pumping) return;
    this.pumping = true;
    try {
      while (this.pending.length) {
        const clip = this.pending.shift()!;
        if (clip.generation !== this.generation) {
          clip.resolve();
          continue;
        }
        const sound = clip.kind === "win" ? this.winClip : this.clipFor(clip.number!);
        await this.play(sound, clip.generation);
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

  /** Resolves when the clip ends, fails, or stalls - never overlaps the next. */
  private play(sound: Howl, generation: number): Promise<void> {
    return new Promise((resolve) => {
      if (generation !== this.generation) {
        resolve();
        return;
      }
      let settled = false;
      let timeout: number | undefined;
      const finish = () => {
        if (settled) return;
        settled = true;
        if (timeout !== undefined) window.clearTimeout(timeout);
        sound.off("end", finish);
        sound.off("playerror", finish);
        sound.off("loaderror", finish);
        if (this.activeFinish === finish) this.activeFinish = null;
        if (this.active === sound) {
          this.active = null;
          this.activeId = null;
        }
        resolve();
      };
      sound.once("end", finish);
      sound.once("playerror", finish);
      sound.once("loaderror", finish);

      const id = sound.play();
      if (id === undefined) {
        finish();
        return;
      }
      this.active = sound;
      this.activeId = id;
      this.activeFinish = finish;
      timeout = window.setTimeout(finish, STALL_TIMEOUT_MS);
    });
  }
}

/**
 * One caller for the whole app: the selection screen warms the clips and the
 * game screen plays them without loading again.
 */
export const callerVoice = new BingoVoicePlayer();
