import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const harness = vi.hoisted(() => {
  type Listener = () => void;
  const state = {
    played: [] as string[],
    stopped: [] as string[],
    playedUnloaded: false,
    autoEnd: true,
    alwaysFail: new Set<string>(),
    failOnce: new Set<string>(),
    loadFailOnce: new Set<string>(),
    loadAlwaysFail: new Set<string>(),
    attempts: new Map<string, number>(),
    loadAttempts: new Map<string, number>(),
  };
  class FakeHowl {
    static instances: FakeHowl[] = [];
    src: string;
    volumeValue: number;
    private listeners = new Map<string, Set<Listener>>();
    private loaded = false;
    private loading = false;
    constructor(public options: { src?: string[]; volume?: number; preload?: boolean | string } = {}) {
      this.src = String(options?.src?.[0] ?? "");
      this.volumeValue = options?.volume ?? 1;
      FakeHowl.instances.push(this);
    }
    once(event: string, fn: Listener) {
      const set = this.listeners.get(event) ?? new Set<Listener>();
      set.add(fn);
      this.listeners.set(event, set);
    }
    off(event: string, fn: Listener) {
      this.listeners.get(event)?.delete(fn);
    }
    play() {
      if (this.state() !== "loaded") state.playedUnloaded = true;
      state.played.push(this.src);
      const attempt = (state.attempts.get(this.src) ?? 0) + 1;
      state.attempts.set(this.src, attempt);
      if (state.alwaysFail.has(this.src)) {
        queueMicrotask(() => this.emit("playerror"));
        return 1;
      }
      if (state.failOnce.has(this.src) && attempt === 1) {
        queueMicrotask(() => this.emit("playerror"));
        return 1;
      }
      if (state.autoEnd) queueMicrotask(() => this.emit("end"));
      return 1;
    }
    state() {
      return this.loaded ? "loaded" : this.loading ? "loading" : "unloaded";
    }
    load() {
      if (this.loaded || this.loading) return this;
      this.loading = true;
      const attempt = (state.loadAttempts.get(this.src) ?? 0) + 1;
      state.loadAttempts.set(this.src, attempt);
      if (state.loadAlwaysFail.has(this.src) || (state.loadFailOnce.has(this.src) && attempt === 1)) {
        queueMicrotask(() => {
          this.loading = false;
          this.emit("loaderror");
        });
        return this;
      }
      queueMicrotask(() => {
        this.loading = false;
        this.loaded = true;
        this.emit("load");
      });
      return this;
    }
    stop() {
      state.stopped.push(this.src);
    }
    unload() {
      this.loaded = false;
      this.loading = false;
      return null;
    }
    private emit(event: string) {
      for (const fn of [...(this.listeners.get(event) ?? [])]) fn();
    }
  }
  const howler = { ctx: { state: "running", resume: () => {} } };
  return { state, FakeHowl, howler };
});

vi.mock("howler", () => ({ Howl: harness.FakeHowl, Howler: harness.howler }));

import {
  BINGO_LETTERS,
  BingoVoicePlayer,
  bingoCallAudioPath,
  bingoWinAudioPath,
  getBingoLetter,
} from "./bingoVoice";

beforeEach(() => {
  harness.state.played = [];
  harness.state.stopped = [];
  harness.state.playedUnloaded = false;
  harness.state.autoEnd = true;
  harness.state.alwaysFail.clear();
  harness.state.failOnce.clear();
  harness.state.loadFailOnce.clear();
  harness.state.loadAlwaysFail.clear();
  harness.state.attempts.clear();
  harness.state.loadAttempts.clear();
  harness.FakeHowl.instances = [];
  harness.howler.ctx.state = "running";
  harness.howler.ctx.resume = () => {};
  delete (harness.howler as unknown as { state?: string }).state;
  // The caller schedules with window timers; the node test env has none.
  vi.stubGlobal("window", {
    setTimeout: (...args: Parameters<typeof setTimeout>) => globalThis.setTimeout(...args),
    clearTimeout: (...args: Parameters<typeof clearTimeout>) => globalThis.clearTimeout(...args),
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("bingo caller voice", () => {
  it("maps all 75 numbers to the sounds folder and its 15-number B/I/N/G/O columns", () => {
    expect(BINGO_LETTERS).toEqual(["B", "I", "N", "G", "O"]);
    expect(bingoWinAudioPath()).toBe("/sounds/bingowin.mp3");
    for (let number = 1; number <= 75; number += 1) {
      const letter = BINGO_LETTERS[Math.floor((number - 1) / 15)];
      expect(getBingoLetter(number)).toBe(letter);
      expect(bingoCallAudioPath(number)).toBe(`/sounds/${letter}${number}.mp3`);
    }
  });

  it("rejects numbers outside the 1–75 caller assets", () => {
    for (const number of [0, 76, -1, 1.5, Number.NaN]) {
      expect(() => getBingoLetter(number)).toThrow(RangeError);
      expect(() => bingoCallAudioPath(number)).toThrow(RangeError);
    }
  });

  it("announces every call in order after the clip is loaded", async () => {
    const player = new BingoVoicePlayer();
    for (const number of [2, 17, 32]) await player.enqueueNumber(number);

    expect(harness.state.played).toEqual([2, 17, 32].map(bingoCallAudioPath));
    expect(harness.state.playedUnloaded).toBe(false);
    player.stop();
  });

  it("preserves every call in a burst instead of dropping announcements", async () => {
    const player = new BingoVoicePlayer();
    const numbers = [2, 17, 32, 47, 62];
    await Promise.all(numbers.map((number) => player.enqueueNumber(number)));

    expect(harness.state.played).toEqual(numbers.map(bingoCallAudioPath));
    expect(harness.state.playedUnloaded).toBe(false);
    player.stop();
  });

  it("finishes every queued number call before playing the win cue", async () => {
    const player = new BingoVoicePlayer();
    const call = player.enqueueNumber(2);
    const older = player.enqueueNumber(17);
    const newest = player.enqueueNumber(62);
    const win = player.playWin();
    await Promise.all([call, older, newest, win]);

    expect(harness.state.played).toEqual([
      bingoCallAudioPath(2), bingoCallAudioPath(17), bingoCallAudioPath(62), bingoWinAudioPath(),
    ]);
    player.stop();
  });

  it("retries a playback error instead of skipping the call", async () => {
    harness.state.failOnce.add(bingoCallAudioPath(2));
    const player = new BingoVoicePlayer();
    await player.enqueueNumber(2);

    expect(harness.state.played).toEqual([bingoCallAudioPath(2), bingoCallAudioPath(2)]);
    expect(harness.state.attempts.get(bingoCallAudioPath(2))).toBe(2);
    player.stop();
  });

  it("reloads a clip after a load error and still plays the call", async () => {
    harness.state.loadFailOnce.add(bingoCallAudioPath(2));
    const player = new BingoVoicePlayer();
    await player.enqueueNumber(2);

    expect(harness.state.played).toEqual([bingoCallAudioPath(2)]);
    expect(harness.state.loadAttempts.get(bingoCallAudioPath(2))).toBe(2);
    player.stop();
  });

  it("stops and retries a stalled clip before moving the queue on", async () => {
    vi.useFakeTimers();
    harness.state.autoEnd = false;
    const player = new BingoVoicePlayer();
    const first = player.enqueueNumber(2);
    const second = player.enqueueNumber(17);

    await vi.advanceTimersByTimeAsync(40_000);
    await Promise.all([first, second]);

    expect(harness.state.played).toEqual([
      ...Array.from({ length: 3 }, () => bingoCallAudioPath(2)),
      ...Array.from({ length: 3 }, () => bingoCallAudioPath(17)),
    ]);
    expect(harness.state.stopped).toEqual([
      ...Array.from({ length: 3 }, () => bingoCallAudioPath(2)),
      ...Array.from({ length: 3 }, () => bingoCallAudioPath(17)),
    ]);
    player.stop();
  });

  it("preloads all caller clips during selection", async () => {
    const player = new BingoVoicePlayer();
    await player.preloadAll();
    expect(harness.FakeHowl.instances.filter((clip) => clip.src.startsWith("/sounds/"))).toHaveLength(76);
    player.stop();
  });

  it("stops the current clip and drops queued calls when disabled", async () => {
    harness.state.autoEnd = false;
    const player = new BingoVoicePlayer();
    const first = player.enqueueNumber(2);
    const second = player.enqueueNumber(17);
    const idle = player.whenIdle();
    await new Promise((resolve) => setTimeout(resolve, 0));
    player.stop();
    await Promise.all([first, second, idle]);

    expect(harness.state.played).toEqual([bingoCallAudioPath(2)]);
    expect(harness.state.stopped).toEqual([bingoCallAudioPath(2)]);
  });

  it("resumes a suspended context directly even when Howler still reports running", () => {
    const resume = vi.fn(() => {
      harness.howler.ctx.state = "running";
    });
    harness.howler.ctx.state = "suspended";
    harness.howler.ctx.resume = resume;
    (harness.howler as unknown as { state?: string }).state = "running";
    const player = new BingoVoicePlayer();

    player.unlock();

    expect(resume).toHaveBeenCalledTimes(1);
    expect(harness.state.played).toHaveLength(1);
    expect(harness.state.played[0].startsWith("data:audio/mp3;base64,")).toBe(true);
  });

  it("retries a call instead of counting a silent suspended-context end as delivered", async () => {
    harness.howler.ctx.state = "suspended";
    harness.howler.ctx.resume = () => {};
    const player = new BingoVoicePlayer();

    await player.enqueueNumber(2);

    expect(harness.state.played).toEqual(Array.from({ length: 3 }, () => bingoCallAudioPath(2)));
    expect(harness.state.stopped).toEqual(Array.from({ length: 3 }, () => bingoCallAudioPath(2)));
  });

  it("resumes the audio context and plays a silent clip once, inside a gesture", () => {
    const resume = vi.fn();
    harness.howler.ctx.state = "suspended";
    harness.howler.ctx.resume = resume;
    const player = new BingoVoicePlayer();

    player.unlock();
    player.unlock();

    expect(resume).toHaveBeenCalledTimes(1);
    expect(harness.state.played).toHaveLength(1);
    expect(harness.state.played[0].startsWith("data:audio/mp3;base64,")).toBe(true);
  });
});
