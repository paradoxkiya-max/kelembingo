const AMHARIC_LANGUAGE = /^am([_-]|$)/i;
const AMHARIC_VOICE_NAME = /amharic|ethiopia/i;

function isAmharicVoice(voice: SpeechSynthesisVoice): boolean {
  return AMHARIC_LANGUAGE.test(voice.lang) || AMHARIC_VOICE_NAME.test(voice.name);
}

/** Speaks only with an identified Amharic voice; never substitutes an unrelated locale. */
export function speakAmharic(text: string): boolean {
  if (
    typeof window === "undefined" ||
    !window.speechSynthesis ||
    typeof SpeechSynthesisUtterance === "undefined"
  ) {
    return false;
  }

  const synthesis = window.speechSynthesis;
  const voice = synthesis.getVoices().find(isAmharicVoice);
  if (!voice) {
    console.warn("[bingo-voice] Winner speech skipped: no Amharic speech voice is available on this device.");
    return false;
  }

  const utterance = new SpeechSynthesisUtterance(text);
  utterance.voice = voice;
  utterance.lang = voice.lang || "am-ET";
  utterance.rate = 1.12;
  utterance.pitch = 1;
  try {
    synthesis.speak(utterance);
    return true;
  } catch {
    console.warn("[bingo-voice] Winner speech failed in the device's Amharic speech engine.");
    return false;
  }
}
