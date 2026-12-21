import json
import shutil
import subprocess
import uuid

from pathlib import Path


class WhisperTranscriber:

    def __init__(
        self,
        executable_path=None,
        model_path=None,
        output_dir=None,
        threads=2,
        timeout=1800,
    ):

        self.project_root = Path(__file__).resolve().parents[2]

        bundled_executable = (
            self.project_root
            / "models"
            / "transcription"
            / "whisper.cpp"
            / "Release"
            / "whisper-cli.exe"
        )
        if executable_path is not None:
            self.executable_path = Path(executable_path)
        elif bundled_executable.is_file():
            self.executable_path = bundled_executable
        else:
            self.executable_path = shutil.which("whisper-cli")

        self.model_path = Path(
            model_path or (
                self.project_root
                / "models"
                / "transcription"
                / "ggml-tiny.bin"
            )
        )

        self.output_dir = Path(
            output_dir or (
                self.project_root
                / "media"
                / "output"
                / "transcriptions"
            )
        )

        self.threads = max(1, int(threads))
        self.timeout = timeout

        self._validate_installation()

    def _validate_installation(self):

        if self.executable_path is None:
            raise FileNotFoundError(
                "Whisper executable not found. Bundle whisper-cli or install it on PATH."
            )

        if isinstance(self.executable_path, Path) and not self.executable_path.is_file():
            raise FileNotFoundError(
                f"Whisper executable not found: {self.executable_path}"
            )

        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"Whisper model not found: {self.model_path}"
            )

        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _timestamp_to_ms(timestamp):

        hours, minutes, seconds = timestamp.split(":")
        seconds, milliseconds = seconds.split(",")

        return (
            int(hours) * 3600000
            + int(minutes) * 60000
            + int(seconds) * 1000
            + int(milliseconds)
        )

    def transcribe(self, audio_path, language="auto"):

        audio_path = Path(audio_path).resolve()

        if not audio_path.is_file():
            raise FileNotFoundError(
                f"Audio file not found: {audio_path}"
            )

        output_prefix = self.output_dir / (
            f"transcription_{uuid.uuid4().hex}"
        )

        command = [
            str(self.executable_path),
            "-m", str(self.model_path),
            "-f", str(audio_path),
            "-l", language,
            "-t", str(self.threads),
            "-ng",
            "-oj",
            "-of", str(output_prefix),
        ]

        try:
            process = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                check=False,
            )

        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "Whisper transcription timed out."
            ) from exc

        if process.returncode != 0:
            raise RuntimeError(
                "Whisper transcription failed.\n"
                f"Exit code: {process.returncode}\n"
                f"Error: {process.stderr[-3000:]}"
            )

        json_path = output_prefix.with_suffix(".json")

        if not json_path.is_file():
            raise RuntimeError(
                "Whisper finished but did not produce its JSON output."
            )

        try:
            with json_path.open("r", encoding="utf-8") as file:
                data = json.load(file)

        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"Could not read Whisper JSON output: {json_path}"
            ) from exc

        segments = []

        for item in data.get("transcription", []):

            timestamps = item.get("timestamps", {})
            start = timestamps.get("from")
            end = timestamps.get("to")

            if not start or not end:
                continue

            segments.append({
                "start": start,
                "end": end,
                "start_ms": self._timestamp_to_ms(start),
                "end_ms": self._timestamp_to_ms(end),
                "text": item.get("text", "").strip(),
            })

        return {
            "language": data.get("result", {}).get("language"),
            "model": data.get("model", {}).get("type"),
            "audio_path": str(audio_path),
            "json_path": str(json_path),
            "segments": segments,
            "text": " ".join(
                segment["text"] for segment in segments
            ),
        }
