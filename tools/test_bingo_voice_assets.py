from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / "dashboard-react/client/public/audio/bingo-caller"
LETTERS = "BINGO"
LETTER_NUMBER_GAP_SECONDS = 0.55
BETWEEN_CALLS_GAP_SECONDS = 0.25


def duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


letter_durations = {}
for letter in LETTERS:
    path = AUDIO / "letters" / f"{letter}.mp3"
    assert path.is_file() and path.stat().st_size > 0, f"Missing letter clip: {path}"
    letter_durations[letter] = duration(path)

number_durations = {}
for number in range(1, 76):
    path = AUDIO / "numbers" / f"{number:03}.mp3"
    assert path.is_file() and path.stat().st_size > 0, f"Missing number clip: {path}"
    number_durations[number] = duration(path)

assert len(list((AUDIO / "letters").glob("*.mp3"))) == 5
assert len(list((AUDIO / "numbers").glob("*.mp3"))) == 75
reference_calls = ("B1", "I16", "N31", "G46", "O61")
for call in reference_calls:
    path = AUDIO / "reference" / f"{call}.mp3"
    assert path.is_file() and path.stat().st_size > 0, f"Missing reference call clip: {path}"
    assert 0 < duration(path) < 3, f"Unexpected reference clip duration for {call}: {duration(path):.3f}s"
for label, clip_duration in [*letter_durations.items(), *number_durations.items()]:
    assert 0 < clip_duration < 3, f"Unexpected duration for {label}: {clip_duration:.3f}s"

longest_call = max(
    letter_durations[LETTERS[(number - 1) // 15]]
    + number_durations[number]
    + LETTER_NUMBER_GAP_SECONDS
    + BETWEEN_CALLS_GAP_SECONDS
    for number in range(1, 76)
)
assert longest_call < 5, f"Longest caller sequence is {longest_call:.3f}s"
print(
    "bingo caller asset contract: PASS "
    f"(5 letters, 75 Amharic numbers; longest complete call {longest_call:.3f}s / 5.000s)"
)
