import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  BETWEEN_CALLS_GAP_MS,
  BINGO_CALL_INTERVAL_MS,
  BINGO_LETTERS,
  BingoVoicePlayer,
  LETTER_NUMBER_GAP_MS,
  bingoLetterAudioPath,
  bingoNumberAudioPath,
  bingoReferenceAudioPath,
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
  vi.unstubAllGlobals();
});

describe("bingo caller voice", () => {
  it("maps all 75 numbers to their standard 15-number B/I/N/G/O columns", () => {
    expect(BINGO_LETTERS).toEqual(["B", "I", "N", "G", "O"]);
    expect(BINGO_CALL_INTERVAL_MS).toBe(5_000);
    expect(LETTER_NUMBER_GAP_MS).toBe(550);
    expect(BETWEEN_CALLS_GAP_MS).toBe(250);
    for (let number = 1; number <= 75; number += 1) {
      expect(getBingoLetter(number)).toBe(BINGO_LETTERS[Math.floor((number - 1) / 15)]);
      expect(bingoNumberAudioPath(number)).toBe(
        `/audio/bingo-caller/numbers/${String(number).padStart(3, "0")}.mp3`,
      );
    }
    expect([1, 15, 16, 30, 31, 45, 46, 60, 61, 75].map(getBingoLetter)).toEqual([
      "B", "B", "I", "I", "N", "N", "G", "G", "O", "O",
    ]);
  });

  it("rejects numbers outside the 1–75 caller assets", () => {
    for (const number of [0, 76, -1, 1.5, Number.NaN]) {
      expect(() => getBingoLetter(number)).toThrow(RangeError);
      expect(() => bingoNumberAudioPath(number)).toThrow(RangeError);
    }
  });

  it("plays each English letter before its number and preserves queued order", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer(0);
    await Promise.all([2, 17, 32, 47, 62].map((number) => player.enqueueNumber(number)));

    expect(played).toEqual([
      bingoLetterAudioPath("B"), bingoNumberAudioPath(2),
      bingoLetterAudioPath("I"), bingoNumberAudioPath(17),
      bingoLetterAudioPath("N"), bingoNumberAudioPath(32),
      bingoLetterAudioPath("G"), bingoNumberAudioPath(47),
      bingoLetterAudioPath("O"), bingoNumberAudioPath(62),
    ]);
    player.stop();
  });

  it("plays the five supplied complete-call reference clips without duplicating their letter", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer(0);
    const numbers = [1, 16, 31, 46, 61];
    await Promise.all(numbers.map((number) => player.enqueueNumber(number)));

    expect(played).toEqual(numbers.map((number) => bingoReferenceAudioPath(number)));
    player.stop();
  });

  it("falls back to the prerecorded letter and number if a reference clip cannot play", async () => {
    installAudioMocks();
    const player = new BingoVoicePlayer(0);
    const referencePath = bingoReferenceAudioPath(1)!;
    failedAudioPaths.add(referencePath);
    await player.enqueueNumber(1);

    expect(played).toEqual([referencePath, bingoLetterAudioPath("B"), bingoNumberAudioPath(1)]);
    player.stop();
  });

  it("continues with the prerecorded number when a letter clip fails", async () => {
    installAudioMocks();
    for (const letter of ["N", "G", "O"] as const) {
      failedAudioPaths.add(bingoLetterAudioPath(letter));
    }
    rejectedAudioPaths.add(bingoLetterAudioPath("I"));
    const player = new BingoVoicePlayer(0);
    const calls = [75, 30, 67, 52, 19, 65, 45, 40];
    await Promise.all(calls.map((number) => player.enqueueNumber(number)));

    expect(played).toEqual(calls.flatMap((number) => {
      const letterPath = bingoLetterAudioPath(getBingoLetter(number));
      return [letterPath, letterPath, bingoNumberAudioPath(number)];
    }));
    player.stop();
  }, 15_000);

  it("retries a transient letter playback failure with a fresh prerecorded audio element", async () => {
    installAudioMocks();
    transientFailurePaths.add(bingoLetterAudioPath("I"));
    const player = new BingoVoicePlayer(0);
    await player.enqueueNumber(17);

    expect(played).toEqual([
      bingoLetterAudioPath("I"), bingoLetterAudioPath("I"), bingoNumberAudioPath(17),
    ]);
    expect(audioInstances.get(bingoLetterAudioPath("I"))).toBe(2);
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

    expect(played).toEqual([bingoLetterAudioPath("B")]);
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
    await vi.advanceTimersByTimeAsync(LETTER_NUMBER_GAP_MS);
    await vi.advanceTimersByTimeAsync(BINGO_CALL_INTERVAL_MS - LETTER_NUMBER_GAP_MS - 1);
    expect(playTimes).toEqual([startedAt, startedAt + LETTER_NUMBER_GAP_MS]);

    await vi.advanceTimersByTimeAsync(1);
    await vi.advanceTimersByTimeAsync(LETTER_NUMBER_GAP_MS + BETWEEN_CALLS_GAP_MS);
    await Promise.all([first, second]);
    expect(playTimes[2]).toBe(startedAt + BINGO_CALL_INTERVAL_MS);
    player.stop();
    vi.useRealTimers();
  });
});
