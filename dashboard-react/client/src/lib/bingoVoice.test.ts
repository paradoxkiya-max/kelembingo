import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  BETWEEN_CALLS_GAP_MS,
  BINGO_CALL_INTERVAL_MS,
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
const failedAudioPaths = new Set<string>();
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
    const event = failedAudioPaths.has(this.src) ? "error" : "ended";
    if (autoEnd || event === "error") {
      queueMicrotask(() => {
        for (const listener of this.listeners.get(event) || []) listener();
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
  failedAudioPaths.clear();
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
    expect(BINGO_CALL_INTERVAL_MS).toBe(5_000);
    expect(BETWEEN_CALLS_GAP_MS).toBe(250);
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

  it("plays one complete announcement per call and preserves queued order", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer(0);
    const numbers = [2, 17, 32, 47, 62];
    await Promise.all(numbers.map((number) => player.enqueueNumber(number)));

    expect(played).toEqual(numbers.map((number) => bingoCallAudioPath(number)));
    player.stop();
  });

  it("retries a transient playback failure with a fresh audio element", async () => {
    installAudioMocks();
    const path = bingoCallAudioPath(17);
    transientFailurePaths.add(path);
    const player = new BingoVoicePlayer(0);
    await player.enqueueNumber(17);

    expect(played).toEqual([path, path]);
    expect(audioInstances.get(path)).toBe(2);
    player.stop();
  });

  it("does not replay a call whose clip is permanently broken", async () => {
    installAudioMocks();
    const path = bingoCallAudioPath(2);
    rejectedAudioPaths.add(path);
    const player = new BingoVoicePlayer(0);
    await player.enqueueNumber(2);

    // One attempt plus one retry, then the queue moves on.
    expect(played).toEqual([path, path]);
    player.stop();
  });

  it("stops the current clip and drops queued calls when disabled", async () => {
    installAudioMocks();
    autoEnd = false;
    const player = new BingoVoicePlayer(0);
    const first = player.enqueueNumber(2);
    const second = player.enqueueNumber(17);
    const idle = player.whenIdle();
    await new Promise((resolve) => setTimeout(resolve, 0));
    player.stop();
    await Promise.all([first, second, idle]);

    expect(played).toEqual([bingoCallAudioPath(2)]);
    expect(pauseCount).toBe(2);
  });

  it("keeps queued calls five seconds apart when realtime snapshots arrive together", async () => {
    installAudioMocks();
    vi.useFakeTimers();
    const startedAt = Date.now();
    const player = new BingoVoicePlayer();
    const first = player.enqueueNumber(2);
    const second = player.enqueueNumber(17);

    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(BETWEEN_CALLS_GAP_MS);
    expect(playTimes).toEqual([startedAt]);

    await vi.advanceTimersByTimeAsync(BINGO_CALL_INTERVAL_MS - BETWEEN_CALLS_GAP_MS);
    expect(playTimes).toEqual([startedAt, startedAt + BINGO_CALL_INTERVAL_MS]);

    await vi.advanceTimersByTimeAsync(BETWEEN_CALLS_GAP_MS);
    await Promise.all([first, second]);
    player.stop();
    vi.useRealTimers();
  });

  it("plays the win jingle after calls that are still queued", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer(0);
    const call = player.enqueueNumber(46);
    const win = player.playWin();
    await Promise.all([call, win]);

    expect(played).toEqual([bingoCallAudioPath(46), bingoWinAudioPath()]);
    player.stop();
  });

  it("drops the win jingle when the voice is stopped", async () => {
    installAudioMocks();
    autoEnd = false;
    const player = new BingoVoicePlayer(0);
    const call = player.enqueueNumber(2);
    const win = player.playWin();
    await new Promise((resolve) => setTimeout(resolve, 0));
    player.stop();
    await Promise.all([call, win]);

    expect(played).toEqual([bingoCallAudioPath(2)]);
  });
});
