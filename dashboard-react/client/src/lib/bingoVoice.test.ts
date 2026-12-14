import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  BETWEEN_CALLS_GAP_MS,
  BINGO_CALL_INTERVAL_MS,
  BINGO_LETTERS,
  BingoVoicePlayer,
  LETTER_NUMBER_GAP_MS,
  bingoLetterAudioPath,
  bingoNumberAudioPath,
  getBingoLetter,
} from "./bingoVoice";

let autoEnd = true;
let played: string[] = [];
let spoken: string[] = [];
let pauseCount = 0;
const failedAudioPaths = new Set<string>();
const rejectedAudioPaths = new Set<string>();

class FakeAudio {
  currentTime = 0;
  preload = "";
  private listeners = new Map<string, Set<() => void>>();

  constructor(readonly src: string) {}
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
    if (rejectedAudioPaths.has(this.src)) {
      return Promise.reject(new Error("synthetic media playback rejection"));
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

class FakeUtterance {
  lang = "";
  voice: unknown = null;
  rate = 1;
  pitch = 1;
  onend: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(readonly text: string) {}
}

const fakeSpeechSynthesis = {
  getVoices: () => [{ lang: "en-US" }],
  speak: (utterance: FakeUtterance) => {
    spoken.push(utterance.text);
    queueMicrotask(() => utterance.onend?.());
  },
  cancel: vi.fn(),
};

function installAudioMocks() {
  vi.stubGlobal("Audio", FakeAudio);
  vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
  vi.stubGlobal("window", {
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    speechSynthesis: fakeSpeechSynthesis,
  });
}

beforeEach(() => {
  autoEnd = true;
  played = [];
  spoken = [];
  pauseCount = 0;
  failedAudioPaths.clear();
  rejectedAudioPaths.clear();
  fakeSpeechSynthesis.cancel.mockClear();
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
    const player = new BingoVoicePlayer();
    await Promise.all([1, 16, 31, 46, 61].map((number) => player.enqueueNumber(number)));

    expect(played).toEqual([
      bingoLetterAudioPath("B"), bingoNumberAudioPath(1),
      bingoLetterAudioPath("I"), bingoNumberAudioPath(16),
      bingoLetterAudioPath("N"), bingoNumberAudioPath(31),
      bingoLetterAudioPath("G"), bingoNumberAudioPath(46),
      bingoLetterAudioPath("O"), bingoNumberAudioPath(61),
    ]);
    expect(spoken).toEqual([]);
    player.stop();
  });

  it("speaks I/N/G/O when their letter clips error or reject playback, before each number", async () => {
    installAudioMocks();
    for (const letter of ["N", "G", "O"] as const) {
      failedAudioPaths.add(bingoLetterAudioPath(letter));
    }
    rejectedAudioPaths.add(bingoLetterAudioPath("I"));
    const player = new BingoVoicePlayer();
    await Promise.all([16, 31, 46, 61].map((number) => player.enqueueNumber(number)));

    expect(spoken).toEqual(["I", "N", "G", "O"]);
    expect(played).toEqual([
      bingoLetterAudioPath("I"), bingoNumberAudioPath(16),
      bingoLetterAudioPath("N"), bingoNumberAudioPath(31),
      bingoLetterAudioPath("G"), bingoNumberAudioPath(46),
      bingoLetterAudioPath("O"), bingoNumberAudioPath(61),
    ]);
    player.stop();
  });

  it("stops the current clip and drops queued calls when disabled", async () => {
    installAudioMocks();
    autoEnd = false;
    const player = new BingoVoicePlayer();
    const first = player.enqueueNumber(1);
    const second = player.enqueueNumber(16);
    await new Promise((resolve) => setTimeout(resolve, 0));
    player.stop();
    await Promise.all([first, second]);

    expect(played).toEqual([bingoLetterAudioPath("B")]);
    expect(pauseCount).toBe(2);
    expect(fakeSpeechSynthesis.cancel).toHaveBeenCalledOnce();
  });
});
