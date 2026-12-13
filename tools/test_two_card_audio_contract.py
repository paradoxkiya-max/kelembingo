from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
game = (ROOT / "dashboard-react/client/src/pages/GameBoard.tsx").read_text()
gateway = (ROOT / "dashboard-react/client/src/lib/gateway.ts").read_text()
voice = (ROOT / "dashboard-react/client/src/lib/bingoVoice.ts").read_text()
audio_root = ROOT / "dashboard-react/client/public/audio/bingo-caller"

# Existing cartela data handling remains untouched by the caller voice feature.
assert "playerApi.cartela(number)" in game
assert "cartela?: number[]" in gateway

# Draw calls use the local letter/number queue; winner narration is separate.
assert 'import { BingoVoicePlayer } from "@/lib/bingoVoice";' in game
assert "voicePlayer.current?.enqueueNumber(number)" in game
assert "voicePlayer.current?.stop()" in game
assert "BINGO_CALL_INTERVAL_MS = 5_000" in voice
assert "LETTER_NUMBER_GAP_MS = 550" in voice
assert "BETWEEN_CALLS_GAP_MS = 250" in voice
assert 'return `/audio/bingo-caller/letters/${letter}.mp3`;' in voice
assert 'return `/audio/bingo-caller/numbers/${String(number).padStart(3, "0")}.mp3`;' in voice
assert "playNumberAudio" not in game
assert "playCartelaAudio" not in game

letter_audio = list((audio_root / "letters").glob("*.mp3"))
number_audio = list((audio_root / "numbers").glob("*.mp3"))
assert {path.stem for path in letter_audio} == set("BINGO")
assert {path.stem for path in number_audio} == {f"{number:03}" for number in range(1, 76)}

print("current cartela and bingo caller audio contract: PASS")
