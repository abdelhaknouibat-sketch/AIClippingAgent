import math
import uuid

from pathlib import Path

from core.media.ffmpeg_manager import FFmpegManager
from core.media.video_inspector import VideoInspector


class SourceMediaAnalyzer:

    def __init__(
        self,
        ffmpeg_manager=None,
        audio_output_dir=None,
        frames_output_dir=None,
    ):

        self.project_root = Path(__file__).resolve().parents[2]

        self.ffmpeg = ffmpeg_manager or FFmpegManager()
        self.inspector = VideoInspector(self.ffmpeg)

        self.audio_output_dir = Path(
            audio_output_dir or (
                self.project_root
                / "media"
                / "output"
                / "audio"
            )
        )

        self.frames_output_dir = Path(
            frames_output_dir or (
                self.project_root
                / "media"
                / "output"
                / "frames"
            )
        )

    @staticmethod
    def _validate_sampling_settings(
        frame_interval_seconds,
        max_frames,
    ):

        if (
            isinstance(frame_interval_seconds, bool)
            or not isinstance(frame_interval_seconds, (int, float))
            or not math.isfinite(frame_interval_seconds)
            or frame_interval_seconds <= 0
        ):
            raise ValueError("Frame interval must be positive.")

        if (
            isinstance(max_frames, bool)
            or not isinstance(max_frames, int)
            or max_frames <= 0
        ):
            raise ValueError("Maximum frames must be a positive integer.")

    def analyze(
        self,
        source_path,
        frame_interval_seconds=5,
        max_frames=30,
    ):

        self._validate_sampling_settings(
            frame_interval_seconds,
            max_frames,
        )

        source = Path(source_path).expanduser().resolve()

        if not source.is_file():
            raise FileNotFoundError(
                f"Source video not found: {source}"
            )

        # STEP 1: Inspect the source video.

        video_info = self.inspector.inspect(source)

        duration = video_info["duration_seconds"]

        if duration is None or duration <= 0:
            raise ValueError(
                "Cannot determine a valid video duration."
            )

        job_id = uuid.uuid4().hex

        # STEP 2: Prepare output directories.

        self.audio_output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.frames_output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        audio_path = None

        # STEP 3: Extract audio when available.

        if video_info["has_audio"]:

            audio_path = (
                self.audio_output_dir
                / f"audio_{job_id}.wav"
            )

            self.ffmpeg.run([

                "-y",

                "-i", str(source),

                "-vn",

                "-ac", "1",

                "-ar", "16000",

                "-c:a", "pcm_s16le",

                str(audio_path),

            ])

            if not audio_path.is_file():
                raise RuntimeError(
                    "Audio extraction did not produce an output file."
                )

        # STEP 4: Calculate representative frame samples.

        sample_count = min(
            max_frames,
            max(
                1,
                math.ceil(duration / frame_interval_seconds),
            ),
        )

        sampling_rate = sample_count / duration

        frame_directory = (
            self.frames_output_dir / job_id
        )

        frame_directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        frame_pattern = (
            frame_directory / "frame_%04d.jpg"
        )

        video_filter = (
            f"fps={sampling_rate:.8f},"
            "scale='min(640,iw)':-2"
        )

        # STEP 5: Extract representative frames.

        self.ffmpeg.run([

            "-y",

            "-i", str(source),

            "-map", "0:v:0",

            "-vf", video_filter,

            "-frames:v", str(sample_count),

            "-q:v", "3",

            str(frame_pattern),

        ])

        frame_paths = sorted(
            frame_directory.glob("frame_*.jpg")
        )

        if not frame_paths:
            raise RuntimeError(
                "Frame extraction did not produce any images."
            )

        # STEP 6: Return structured source information.

        return {

            "status": "completed",

            "job_id": job_id,

            "source": video_info,

            "audio": {
                "available": audio_path is not None,
                "path": (
                    str(audio_path)
                    if audio_path is not None
                    else None
                ),
                "sample_rate": (
                    16000 if audio_path is not None else None
                ),
                "channels": (
                    1 if audio_path is not None else None
                ),
            },

            "visual": {
                "frame_count": len(frame_paths),
                "frame_interval_seconds": frame_interval_seconds,
                "max_frames": max_frames,
                "frame_paths": [
                    str(path) for path in frame_paths
                ],
            },

        }
