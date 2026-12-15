import { Howl, Howler } from "howler";

export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;

// How long a clip may stay silent or stuck before the queue moves on.
const STALL_TIMEOUT_MS = 4_000;
// How many calls may wait behind the one playing. After a long freeze the
// voice follows recent numbers instead of announcing minutes-old history.
const MAX_WAITING_CALLS = 3;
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
  dropped: boolean;
  resolve: () => void;
}

/**
 * Plays the prerecorded caller voice, one complete announcement at a time.
 *
 * Built on Howler like the reference project: the clips are decoded once into
 * memory (preloaded while the player is still choosing cards), the win jingle
 * is ready from the start, and the audio context is unlocked on the first
 * gesture. Calls are played strictly one after another - a clip always ends
 * before the next starts - so nothing overlaps and nothing is skipped.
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

  constructor() {
    this.winClip = new Howl({
      src: [bingoWinAudioPath()],
      preload: true,
      volume: 0.9,
    });
  }

  /**
   * Decode every call clip ahead of time, so a call never spends its
   * five-second window loading. Idempotent.
   */
  preloadAll(): void {
    for (let number = 1; number <= BINGO_NUMBER_COUNT; number += 1) {
      this.clipFor(number);
    }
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
        preload: true,
        volume: 0.8,
        // A broken file is retried next time instead of staying cached.
        onloaderror: () => this.clips.delete(path),
      });
      this.clips.set(path, clip);
    }
    return clip;
  }

  private enqueue(kind: ClipKind, number?: number): Promise<void> {
    const generation = this.generation;
    if (kind === "call" && number !== undefined) this.clipFor(number);
    if (kind === "win") {
      // The round is over: keep only the newest waiting call (the winning
      // number is the last one) so the jingle follows it promptly.
      const calls = this.pending.filter((clip) => clip.kind === "call");
      const newestCall = calls[calls.length - 1];
      for (const waiting of this.pending) {
        if (waiting !== newestCall) waiting.dropped = true;
      }
    } else {
      // Bound the backlog: a long freeze must not leave the voice minutes
      // behind the board. The newest calls are kept.
      const calls = this.pending.filter((clip) => clip.kind === "call");
      for (let index = 0; index < calls.length + 1 - MAX_WAITING_CALLS; index += 1) {
        calls[index].dropped = true;
      }
    }
    return new Promise((resolve) => {
      this.pending.push({ kind, number, generation, dropped: false, resolve });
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
