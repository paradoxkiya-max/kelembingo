import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { speakAmharic } from "./amharicSpeech";

class FakeUtterance {
  lang = "";
  voice: SpeechSynthesisVoice | null = null;
  rate = 1;
  pitch = 1;
  constructor(readonly text: string) {}
}

let voices: SpeechSynthesisVoice[] = [];
let spoken: FakeUtterance[] = [];
const fakeSpeechSynthesis = {
  getVoices: () => voices,
  speak: (utterance: FakeUtterance) => spoken.push(utterance),
};

beforeEach(() => {
  voices = [];
  spoken = [];
  vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
  vi.stubGlobal("window", { speechSynthesis: fakeSpeechSynthesis });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Amharic winner speech", () => {
  it("selects an Amharic voice even when an Arabic voice is listed first", () => {
    const arabic = { lang: "ar-EG", name: "Arabic" } as SpeechSynthesisVoice;
    const amharic = { lang: "am-ET", name: "Amharic" } as SpeechSynthesisVoice;
    voices = [arabic, amharic];

    expect(speakAmharic("Cartela 12")).toBe(true);
    expect(spoken).toHaveLength(1);
    expect(spoken[0].voice).toBe(amharic);
    expect(spoken[0].lang).toBe("am-ET");
  });

  it("does not substitute Arabic or another default voice when Amharic is unavailable", () => {
    voices = [{ lang: "ar-EG", name: "Arabic" } as SpeechSynthesisVoice];
    const warning = vi.spyOn(console, "warn").mockImplementation(() => undefined);

    expect(speakAmharic("Cartela 12")).toBe(false);
    expect(spoken).toHaveLength(0);
    expect(warning).toHaveBeenCalledOnce();
  });
});
