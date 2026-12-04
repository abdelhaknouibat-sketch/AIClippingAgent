import uuid

from pathlib import Path

from core.media.ffmpeg_manager import FFmpegManager
from core.media.video_inspector import VideoInspector


class VideoFinisher:

    POSITIONS = {

        "top": (
            "(w-text_w)/2",
            "60"
        ),

        "center": (
            "(w-text_w)/2",
            "(h-text_h)/2"
        ),

        "bottom": (
            "(w-text_w)/2",
            "h-text_h-60"
        )

    }

    def __init__(self, ffmpeg_manager=None):

        self.ffmpeg = ffmpeg_manager or FFmpegManager()

        self.inspector = VideoInspector(self.ffmpeg)

        self.project_root = Path(__file__).resolve().parents[2]

        self.font_path = Path(
            r"C:\Windows\Fonts\arial.ttf"
        )

        self.text_temp_dir = (
            self.project_root
            / "media"
            / "processing"
            / "text_overlays"
        )

    @staticmethod
    def _escape_filter_path(path):

        value = str(path.resolve()).replace("\\", "/")

        value = value.replace(":", "\\:")

        value = value.replace("'", "\\'")

        return value

    def add_text_overlay(
        self,
        source_path,
        output_path,
        text,
        position="bottom",
        font_size=None,
        color="white",
        box=True,
        overwrite=False
    ):

        source = Path(source_path).expanduser().resolve()

        output = Path(output_path).expanduser().resolve()

        # Validate input.

        if not source.is_file():

            raise FileNotFoundError(
                f"Source video not found: {source}"
            )

        if source == output:

            raise ValueError(
                "Source and output must be different files."
            )

        if output.suffix.lower() != ".mp4":

            raise ValueError(
                "Output must use MP4 format."
            )

        if not isinstance(text, str) or not text.strip():

            raise ValueError(
                "Overlay text cannot be empty."
            )

        if len(text) > 1000:

            raise ValueError(
                "Overlay text exceeds the 1000-character limit."
            )

        if position not in self.POSITIONS:

            raise ValueError(
                "Position must be top, center or bottom."
            )

        if not self.font_path.is_file():

            raise FileNotFoundError(
                f"Font file not found: {self.font_path}"
            )

        if output.exists() and not overwrite:

            raise FileExistsError(
                f"Output already exists: {output}"
            )

        # Inspect original video.

        source_info = self.inspector.inspect(source)

        video_height = source_info["video"]["height"]

        if font_size is None:

            font_size = max(24, video_height // 18)

        if (
            not isinstance(font_size, int)
            or isinstance(font_size, bool)
            or font_size <= 0
        ):

            raise ValueError(
                "Font size must be a positive integer."
            )

        # Prepare temporary text file.

        self.text_temp_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        temporary_text = (
            self.text_temp_dir
            / f"overlay_{uuid.uuid4().hex}.txt"
        )

        try:

            temporary_text.write_text(
                text,
                encoding="utf-8"
            )

            font_path = self._escape_filter_path(
                self.font_path
            )

            text_path = self._escape_filter_path(
                temporary_text
            )

            x_position, y_position = self.POSITIONS[position]

            box_options = (
                ":box=1:boxcolor=black@0.55:boxborderw=14"
                if box else ""
            )

            video_filter = (

                "drawtext="

                f"fontfile='{font_path}':"

                f"textfile='{text_path}':"

                "expansion=none:"

                f"fontcolor={color}:"

                f"fontsize={font_size}:"

                "borderw=2:"

                "bordercolor=black:"

                f"x={x_position}:"

                f"y={y_position}"

                f"{box_options}"

            )

            output.parent.mkdir(
                parents=True,
                exist_ok=True
            )

            arguments = [

                "-i", str(source),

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

            arguments.insert(
                0,
                "-y" if overwrite else "-n"
            )

            arguments.append(str(output))

            print("[VIDEO FINISHER] Adding text overlay...")

            self.ffmpeg.run(arguments)

            # Verify exported video.

            result = self.inspector.inspect(output)

            if (
                result["video"]["width"]
                != source_info["video"]["width"]
            ):

                raise RuntimeError(
                    "Output width does not match source."
                )

            if (
                result["video"]["height"]
                != source_info["video"]["height"]
            ):

                raise RuntimeError(
                    "Output height does not match source."
                )

            return {

                "status": "completed",

                "output_path": str(output),

                "text": text,

                "position": position,

                "video": result

            }

        except Exception:

            if output.exists() and not overwrite:
                output.unlink()

            raise

        finally:

            temporary_text.unlink(missing_ok=True)