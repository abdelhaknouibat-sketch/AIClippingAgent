import subprocess
import shutil

from pathlib import Path


class FFmpegManager:

    def __init__(self):

        project_root = Path(__file__).resolve().parents[2]

        binary_folder = (
            project_root / "tools" / "ffmpeg" / "bin"
        )

        self.ffmpeg = self._find_binary(
            binary_folder / "ffmpeg.exe",
            binary_folder / "ffmpeg",
            "ffmpeg",
        )
        self.ffprobe = self._find_binary(
            binary_folder / "ffprobe.exe",
            binary_folder / "ffprobe",
            "ffprobe",
        )

        self._verify_installation()

    @staticmethod
    def _find_binary(*candidates):
        for candidate in candidates[:-1]:
            path = Path(candidate)
            if path.is_file():
                return path
        return shutil.which(candidates[-1])

    def _verify_installation(self):

        if self.ffmpeg is None:
            raise FileNotFoundError(
                "FFmpeg executable not found. Bundle it under tools/ffmpeg/bin "
                "or install ffmpeg on PATH."
            )

        if self.ffprobe is None:
            raise FileNotFoundError(
                "FFprobe executable not found. Bundle it under tools/ffmpeg/bin "
                "or install ffprobe on PATH."
            )

    @staticmethod
    def _execute(command, timeout=1800):

        try:

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False
            )

        except subprocess.TimeoutExpired as error:

            raise TimeoutError(
                "Media operation exceeded its time limit."
            ) from error

        if result.returncode != 0:

            raise RuntimeError(
                "Media operation failed:\n"
                + result.stderr[-4000:]
            )

        return result

    def run(self, arguments, timeout=1800):

        command = [
            str(self.ffmpeg),
            "-hide_banner",
            "-nostdin",
            *[str(argument) for argument in arguments]
        ]

        return self._execute(command, timeout)

    def probe(self, video_path):

        path = Path(video_path).expanduser().resolve()

        if not path.is_file():
            raise FileNotFoundError(
                f"Video not found: {path}"
            )

        command = [
            str(self.ffprobe),
            "-v", "error",
            "-show_format",
            "-show_streams",
            "-of", "json",
            str(path)
        ]

        result = self._execute(command)

        import json

        return json.loads(result.stdout)

    def check_installation(self):

        ffmpeg_result = self._execute([
            str(self.ffmpeg),
            "-version"
        ])

        ffprobe_result = self._execute([
            str(self.ffprobe),
            "-version"
        ])

        return {
            "ffmpeg": ffmpeg_result.stdout.splitlines()[0],
            "ffprobe": ffprobe_result.stdout.splitlines()[0],
            "status": "operational"
        }