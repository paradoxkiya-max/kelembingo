import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  BINGO_LETTERS,
  BingoVoicePlayer,
  bingoCallAudioPath,
  bingoWinAudioPath,
  getBingoLetter,
} from "./bingoVoice";

let autoEnd = true;
let played: string[] = [];
let playTimes: number[] = [];
let pauseCount = 0;
const rejectedAudioPaths = new Set<string>();
const transientFailurePaths = new Set<string>();
const audioPlayAttempts = new Map<string, number>();
const audioInstances = new Map<string, number>();

class FakeAudio {
  currentTime = 0;
  preload = "";
  private listeners = new Map<string, Set<() => void>>();

  constructor(readonly src: string) {
    audioInstances.set(this.src, (audioInstances.get(this.src) || 0) + 1);
  }
  load() {}
  pause() { pauseCount += 1; }
  addEventListener(type: string, listener: () => void) {
    const listeners = this.listeners.get(type) || new Set<() => void>();
    listeners.add(listener);
    this.listeners.set(type, listeners);
  }
  removeEventListener(type: string, listener: () => void) {
    this.listeners.get(type)?.delete(listener);
  }
  play() {
    played.push(this.src);
    playTimes.push(Date.now());
    const attempts = (audioPlayAttempts.get(this.src) || 0) + 1;
    audioPlayAttempts.set(this.src, attempts);
    if (rejectedAudioPaths.has(this.src)) {
      return Promise.reject(new Error("synthetic media playback rejection"));
    }
    if (transientFailurePaths.has(this.src) && attempts === 1) {
      return Promise.reject(new Error("synthetic transient media playback rejection"));
    }
    if (autoEnd) {
      queueMicrotask(() => {
        for (const listener of this.listeners.get("ended") || []) listener();
      });
    }
    return Promise.resolve();
  }
}


function installAudioMocks() {
  vi.stubGlobal("Audio", FakeAudio);
  vi.stubGlobal("window", {
    setTimeout: (...args: Parameters<typeof setTimeout>) => globalThis.setTimeout(...args),
    clearTimeout: (...args: Parameters<typeof clearTimeout>) => globalThis.clearTimeout(...args),
  });
}

beforeEach(() => {
  autoEnd = true;
  played = [];
  playTimes = [];
  pauseCount = 0;
  rejectedAudioPaths.clear();
  transientFailurePaths.clear();
  audioPlayAttempts.clear();
  audioInstances.clear();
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
    expect([1, 15, 16, 30, 31, 45, 46, 60, 61, 75].map(getBingoLetter)).toEqual([
      "B", "B", "I", "I", "N", "N", "G", "G", "O", "O",
    ]);
  });

  it("rejects numbers outside the 1–75 caller assets", () => {
    for (const number of [0, 76, -1, 1.5, Number.NaN]) {
      expect(() => getBingoLetter(number)).toThrow(RangeError);
      expect(() => bingoCallAudioPath(number)).toThrow(RangeError);
    }
  });

  it("announces every call in order when calls arrive one at a time", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer();
    const numbers = [2, 17, 32, 47, 62];
    for (const number of numbers) await player.enqueueNumber(number);

    expect(played).toEqual(numbers.map((number) => bingoCallAudioPath(number)));
    player.stop();
  });

  it("plays a burst in order without skipping or overlapping", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer();
    // Five numbers delivered within one second, as after a reconnect.
    const numbers = [2, 17, 32, 47, 62];
    const done = numbers.map((number) => player.enqueueNumber(number));
    await Promise.all(done);

    expect(played).toEqual(numbers.map((number) => bingoCallAudioPath(number)));
    player.stop();
  });

  it("finishes a clip before starting the next one", async () => {
    installAudioMocks();
    vi.useFakeTimers();
    autoEnd = false;
    const player = new BingoVoicePlayer();
    const first = player.enqueueNumber(2);
    const second = player.enqueueNumber(17);

    await vi.advanceTimersByTimeAsync(3_000);
    // The first clip is still running: nothing may overlap it.
    expect(played).toEqual([bingoCallAudioPath(2)]);

    await vi.advanceTimersByTimeAsync(1_000);
    expect(played).toEqual([bingoCallAudioPath(2), bingoCallAudioPath(17)]);
    expect(playTimes[1] - playTimes[0]).toBeGreaterThanOrEqual(4_000);

    player.stop();
    await Promise.all([first, second]);
  });

  it("keeps only the newest waiting call when the win arrives", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer();
    const call = player.enqueueNumber(2);
    const older = player.enqueueNumber(17);
    const newest = player.enqueueNumber(62);
    const win = player.playWin();
    await Promise.all([call, older, newest, win]);

    expect(played).toEqual([
      bingoCallAudioPath(2), bingoCallAudioPath(62), bingoWinAudioPath(),
    ]);
    player.stop();
  });

  it("stops the current clip and drops queued calls when disabled", async () => {
    installAudioMocks();
    autoEnd = false;
    const player = new BingoVoicePlayer();
    const first = player.enqueueNumber(2);
    const second = player.enqueueNumber(17);
    const idle = player.whenIdle();
    await new Promise((resolve) => setTimeout(resolve, 0));
    player.stop();
    await Promise.all([first, second, idle]);

    expect(played).toEqual([bingoCallAudioPath(2)]);
    expect(pauseCount).toBe(2);
  });

  it("does not replay a call whose clip is permanently broken", async () => {
    installAudioMocks();
    const path = bingoCallAudioPath(2);
    rejectedAudioPaths.add(path);
    const player = new BingoVoicePlayer();
    await player.enqueueNumber(2);

    // One attempt plus one quick retry, then the caller moves on.
    expect(played).toEqual([path, path]);
    player.stop();
  });

  it("retries a transient playback failure with a fresh audio element", async () => {
    installAudioMocks();
    const path = bingoCallAudioPath(17);
    transientFailurePaths.add(path);
    const player = new BingoVoicePlayer();
    await player.enqueueNumber(17);

    expect(played).toEqual([path, path]);
    expect(audioInstances.get(path)).toBe(2);
    player.stop();
  });

  it("unlocks media once, inside the first user gesture", () => {
    installAudioMocks();
    const player = new BingoVoicePlayer();
    player.unlock();
    player.unlock();

    expect(played).toHaveLength(1);
    expect(played[0].startsWith("data:audio/wav;base64,")).toBe(true);
  });

  it("preloads all 75 calls and the win clip through the HTTP cache", async () => {
    const fetched: string[] = [];
    vi.stubGlobal("fetch", (path: string) => {
      fetched.push(path);
      return Promise.resolve({ ok: true });
    });
    const player = new BingoVoicePlayer();
    player.preloadAll();
    player.preloadAll();
    await vi.waitFor(() => expect(fetched).toHaveLength(76));

    expect(new Set(fetched).size).toBe(76);
    expect(fetched).toContain(bingoCallAudioPath(1));
    expect(fetched).toContain(bingoCallAudioPath(75));
    expect(fetched).toContain(bingoWinAudioPath());
  });
});
