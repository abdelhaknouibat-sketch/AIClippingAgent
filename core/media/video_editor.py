import math

from pathlib import Path

from core.media.ffmpeg_manager import FFmpegManager
from core.media.video_inspector import VideoInspector


class VideoEditor:

    def __init__(self, ffmpeg_manager=None):

        self.ffmpeg = ffmpeg_manager or FFmpegManager()

        self.inspector = VideoInspector(self.ffmpeg)

    def create_clip(
        self,
        source_path,
        output_path,
        start_seconds,
        duration_seconds,
        width=720,
        height=1280,
        overwrite=False
    ):

        source = Path(source_path).expanduser().resolve()

        output = Path(output_path).expanduser().resolve()

        # Validate source.

        if not source.is_file():
            raise FileNotFoundError(
                f"Source video not found: {source}"
            )

        if source == output:
            raise ValueError(
                "Source and output paths must be different."
            )

        if output.suffix.lower() != ".mp4":
            raise ValueError("Output must use MP4 format.")

        # Validate timing.

        for value, name in [
            (start_seconds, "Start time"),
            (duration_seconds, "Duration")
        ]:

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f"Invalid {name}.")

        if start_seconds < 0 or duration_seconds <= 0:
            raise ValueError("Invalid clipping interval.")

        # Validate resolution.

        for value, name in [
            (width, "Width"),
            (height, "Height")
        ]:

            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value <= 0
                or value % 2 != 0
            ):
                raise ValueError(
                    f"{name} must be a positive even integer."
                )

        # Inspect original video.

        source_info = self.inspector.inspect(source)

        source_duration = source_info["duration_seconds"]

        if source_duration is None:
            raise ValueError(
                "Cannot determine source video duration."
            )

        if start_seconds + duration_seconds > source_duration + 0.05:
            raise ValueError(
                "Requested clip exceeds source video duration."
            )

        if output.exists() and not overwrite:
            raise FileExistsError(
                f"Output already exists: {output}"
            )

        output.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        video_filter = (
            f"scale={width}:{height}:"
            "force_original_aspect_ratio=increase,"
            f"crop={width}:{height},"
            "setsar=1"
        )

        arguments = [

            "-i", str(source),

            "-ss", str(start_seconds),

            "-t", str(duration_seconds),

            "-map", "0:v:0",

            "-map", "0:a?",

            "-vf", video_filter,

            "-c:v", "libx264",

            "-preset", "ultrafast",

            "-crf", "28",

            "-pix_fmt", "yuv420p",

            "-c:a", "aac",

            "-b:a", "128k",

            "-movflags", "+faststart",

            "-sn",

            "-dn"

        ]

        if overwrite:
            arguments.insert(0, "-y")
        else:
            arguments.insert(0, "-n")

        arguments.append(str(output))

        print("[VIDEO EDITOR] Processing video...")

        self.ffmpeg.run(arguments)

        print("[VIDEO EDITOR] Export completed.")

        # Inspect exported video.

        result = self.inspector.inspect(output)

        return {
            "status": "completed",
            "output_path": str(output),
            "requested_duration": duration_seconds,
            "video": result
        }