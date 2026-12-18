import { Howl, Howler } from "howler";

export const BINGO_LETTERS = ["B", "I", "N", "G", "O"] as const;
export const BINGO_NUMBER_COUNT = 75;

// Give slow mobile-data requests time to load before abandoning a clip.
const LOAD_TIMEOUT_MS = 8_000;
// Every clip is shorter than three seconds; a started clip that never ends is
// stopped and retried instead of being left behind as a late "ghost" call.
const PLAY_TIMEOUT_MS = 6_000;
const PRELOAD_CONCURRENCY = 8;
const MAX_PLAY_ATTEMPTS = 3;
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
type LoadResult = "loaded" | "error" | "timeout" | "cancelled";
type PlayResult = "ended" | "failed" | "stalled" | "cancelled";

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
 * memory (preloaded as soon as the player enters the site), the win jingle is
 * ready from the start, and the audio context is unlocked on the first gesture.
 * Calls play strictly in order: a clip is fully loaded before playback starts,
 * transient failures are retried, and a stalled clip is stopped before moving
 * on so it can never play late over a later call.
 */
export class BingoVoicePlayer {
  private readonly clips = new Map<string, Howl>();
  private winClip: Howl;
  private unlockClip: Howl | null = null;
  private pending: QueuedClip[] = [];
  private idleResolvers: (() => void)[] = [];
  private loadWaitCancels = new Set<() => void>();
  private pumping = false;
  private active: Howl | null = null;
  private activeId: number | null = null;
  private activeFinish: (() => void) | null = null;
  private generation = 0;
  private unlocked = false;
  private lastUnlockAt = 0;
  private preloadTask: Promise<void> | null = null;

  constructor() {
    this.winClip = this.createWinClip();
    const ctx = Howler.ctx;
    if (ctx && typeof ctx.addEventListener === "function") {
      ctx.addEventListener("statechange", () => {
        if (ctx.state === "running") this.syncHowlerRunning();
      });
    }
  }

  private createWinClip(): Howl {
    return new Howl({
      src: [bingoWinAudioPath()],
      preload: true,
      volume: 0.9,
    });
  }

  /**
   * Load call clips as soon as the app opens with bounded network concurrency.
   */
  preloadAll(): Promise<void> {
    if (this.preloadTask) return this.preloadTask;
    const numbers = Array.from({ length: BINGO_NUMBER_COUNT }, (_, index) => index + 1);
    let cursor = 0;
    const worker = async () => {
      while (cursor < numbers.length) {
        const number = numbers[cursor++];
        const path = bingoCallAudioPath(number);
        for (let attempt = 0; attempt < MAX_PLAY_ATTEMPTS; attempt += 1) {
          const sound = this.clipFor(number);
          const result = await this.waitForLoad(sound, LOAD_TIMEOUT_MS);
          if (result === "loaded" || result === "timeout") break;
          this.discardClip(path, sound);
        }
        // A timeout leaves the request in flight in the map so the next wait
        // (or the game call) can finish loading the same clip instead of
        // starting a duplicate request.
      }
    };
    this.preloadTask = Promise.all(Array.from({ length: PRELOAD_CONCURRENCY }, worker))
      .then(() => undefined)
      .finally(() => {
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

  private syncHowlerRunning(): void {
    const ctx = Howler.ctx;
    if (!ctx || ctx.state !== "running") return;
    const internals = Howler as unknown as {
      state?: string;
      _howls?: Array<{ _emit?: (event: string) => void }>;
    };
    const previousState = internals.state;
    internals.state = "running";
    if (previousState === "running") return;
    // Any play() queued while Howler thought the context was suspended is
    // waiting for this event; release it as soon as the context is running.
    for (const howl of internals._howls ?? []) {
      try {
        howl._emit?.("resume");
      } catch {
        // Ignore a Howl that is being torn down.
      }
    }
  }

  /**
   * Resume the shared audio context directly. Mobile WebViews can suspend the
   * context while the app is backgrounded or another route is open, sometimes
   * without updating Howler's own state, so calling Howler's auto-resume alone
   * is not enough.
   */
  resume(): void {
    const ctx = Howler.ctx;
    if (!ctx) return;
    if (ctx.state === "running") {
      this.syncHowlerRunning();
      return;
    }
    try {
      const result = ctx.resume();
      if (result && typeof result.then === "function") {
        void result.then(() => this.syncHowlerRunning()).catch(() => undefined);
      } else {
        this.syncHowlerRunning();
      }
    } catch {
      // Some WebViews only allow this inside a real gesture; unlock() retries.
    }
  }

  /**
   * Call from a user gesture before a call. Resuming the context and playing a
   * silent clip is what activates audio in mobile WebViews. Safe to call on
   * every gesture and recovers if the device suspended audio while away.
   */
  unlock(): void {
    const ctx = Howler.ctx;
    const howler = Howler as unknown as { state?: string };
    const contextRunning = !ctx || ctx.state === "running";
    const howlerRunning = howler.state === undefined || howler.state === "running";
    if (this.unlocked && contextRunning && howlerRunning) return;
    const now = Date.now();
    if (now - this.lastUnlockAt < 250) return;
    this.lastUnlockAt = now;
    this.resume();
    if (this.unlocked && contextRunning && howlerRunning) return;
    try {
      if (!this.unlockClip) {
        this.unlockClip = new Howl({
          src: [SILENT_MP3],
          volume: 0,
          preload: true,
          onplay: () => {
            this.unlocked = true;
          },
          onplayerror: () => {
            this.unlocked = false;
          },
          onloaderror: () => {
            this.unlocked = false;
          },
        });
      }
      this.unlockClip.play();
    } catch {
      this.unlocked = false;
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
    const cancels = Array.from(this.loadWaitCancels);
    this.loadWaitCancels.clear();
    for (const cancelLoad of cancels) cancelLoad();
    const active = this.active;
    const activeId = this.activeId;
    const finish = this.activeFinish;
    this.active = null;
    this.activeId = null;
    this.activeFinish = null;
    if (finish) {
      finish();
    } else if (active && activeId !== null) {
      try {
        active.stop(activeId);
      } catch {
        // Already stopped or never started.
      }
    }
  }

  private clipFor(number: number): Howl {
    const path = bingoCallAudioPath(number);
    let clip = this.clips.get(path);
    if (!clip) {
      clip = new Howl({
        src: [path],
        preload: false,
        volume: 0.8,
        // A broken file is dropped so the next attempt loads a fresh copy.
        onloaderror: () => {
          if (this.clips.get(path) === clip) this.clips.delete(path);
        },
      });
      this.clips.set(path, clip);
    }
    return clip;
  }

  private primeClip(number: number): void {
    const sound = this.clipFor(number);
    if (sound.state() === "unloaded") {
      try {
        sound.load();
      } catch {
        // waitForLoad will retry when this call's turn arrives.
      }
    }
  }

  private discardClip(path: string, sound: Howl): void {
    if (this.clips.get(path) === sound) this.clips.delete(path);
    try {
      sound.unload();
    } catch {
      // The loader may have already torn this sound down.
    }
  }

  private replaceWinClip(sound: Howl): void {
    if (this.winClip !== sound) return;
    this.winClip = this.createWinClip();
    try {
      sound.unload();
    } catch {
      // Already unloaded.
    }
  }

  private waitForLoad(sound: Howl, timeoutMs: number, cancellable = false): Promise<LoadResult> {
    if (sound.state() === "loaded") return Promise.resolve("loaded");
    return new Promise((resolve) => {
      let settled = false;
      let timeout: number | undefined;
      const finish = (result: LoadResult) => {
        if (settled) return;
        settled = true;
        if (timeout !== undefined) window.clearTimeout(timeout);
        sound.off("load", onLoad);
        sound.off("loaderror", onError);
        if (cancellable) this.loadWaitCancels.delete(cancel);
        resolve(result);
      };
      const onLoad = () => finish("loaded");
      const onError = () => finish("error");
      const cancel = () => finish("cancelled");
      sound.once("load", onLoad);
      sound.once("loaderror", onError);
      if (cancellable) this.loadWaitCancels.add(cancel);
      if (sound.state() === "unloaded") {
        try {
          sound.load();
        } catch {
          finish("error");
          return;
        }
      }
      if (!settled) timeout = window.setTimeout(() => finish("timeout"), timeoutMs);
    });
  }

  private enqueue(kind: ClipKind, number?: number): Promise<void> {
    const generation = this.generation;
    if (kind === "call" && number !== undefined) this.primeClip(number);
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
        await this.playClip(clip.kind, clip.number, clip.generation);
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

  private async playClip(kind: ClipKind, number: number | undefined, generation: number): Promise<void> {
    for (let attempt = 0; attempt < MAX_PLAY_ATTEMPTS; attempt += 1) {
      if (generation !== this.generation) return;
      const path = kind === "win" ? bingoWinAudioPath() : bingoCallAudioPath(number!);
      const sound = kind === "win" ? this.winClip : this.clipFor(number!);
      const loadResult = await this.waitForLoad(sound, LOAD_TIMEOUT_MS, true);
      if (generation !== this.generation || loadResult === "cancelled") return;
      if (loadResult !== "loaded") {
        if (loadResult === "error") {
          if (kind === "win") this.replaceWinClip(sound);
          else this.discardClip(path, sound);
        }
        continue;
      }
      const result = await this.playLoaded(sound, generation);
      if (generation !== this.generation || result === "ended" || result === "cancelled") return;
      // Failed or stalled playback is retried strictly; a loaded clip is
      // reused (no re-download), while a clip that lost its buffer is reloaded.
      if (sound.state() !== "loaded") {
        if (kind === "win") this.replaceWinClip(sound);
        else this.discardClip(path, sound);
      }
    }
  }

  /** Resolves after the clip ends, fails, stalls, or is cancelled - never overlaps the next. */
  private playLoaded(sound: Howl, generation: number): Promise<PlayResult> {
    return new Promise((resolve) => {
      if (generation !== this.generation) {
        resolve("cancelled");
        return;
      }
      let settled = false;
      let timeout: number | undefined;
      let id: number | null = null;
      const settle = (result: PlayResult) => {
        if (settled) return;
        settled = true;
        if (timeout !== undefined) window.clearTimeout(timeout);
        sound.off("end", onEnd);
        sound.off("playerror", onError);
        sound.off("loaderror", onError);
        if (this.activeFinish === cancel) this.activeFinish = null;
        if (this.active === sound) {
          this.active = null;
          this.activeId = null;
        }
        if (result !== "ended" && id !== null) {
          try {
            // Stopping here prevents a stalled clip from starting late and
            // playing over the next announcement.
            sound.stop(id);
          } catch {
            // Never started or already gone.
          }
        }
        resolve(result);
      };
      const onEnd = () => {
        const ctx = Howler.ctx;
        // If the browser suspended/interrupted audio, Howler can still fire
        // "end" for a silent buffer. Treat that as a failed attempt so the
        // call is retried once audio is running again.
        settle(!ctx || ctx.state === "running" ? "ended" : "failed");
      };
      const onError = () => settle("failed");
      const cancel = () => settle("cancelled");
      sound.once("end", onEnd);
      sound.once("playerror", onError);
      sound.once("loaderror", onError);

      this.resume();
      try {
        id = sound.play();
      } catch {
        id = null;
      }
      if (id === null || id === undefined) {
        settle("failed");
        return;
      }
      this.active = sound;
      this.activeId = id;
      this.activeFinish = cancel;
      timeout = window.setTimeout(() => settle("stalled"), PLAY_TIMEOUT_MS);
    });
  }
}

/**
 * One caller for the whole app: the app shell warms the clips as soon as the
 * player enters and the game screen plays them without loading again.
 */
export const callerVoice = new BingoVoicePlayer();
