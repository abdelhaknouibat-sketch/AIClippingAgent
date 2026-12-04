from fractions import Fraction
from pathlib import Path

from core.media.ffmpeg_manager import FFmpegManager


class VideoInspector:

    def __init__(self, ffmpeg_manager=None):

        self.ffmpeg = ffmpeg_manager or FFmpegManager()

    @staticmethod
    def _read_number(value):

        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _read_frame_rate(value):

        try:

            return float(Fraction(value))

        except (ValueError, ZeroDivisionError, TypeError):
            return None

    def inspect(self, video_path):

        path = Path(video_path).expanduser().resolve()

        if not path.is_file():
            raise FileNotFoundError(
                f"Video not found: {path}"
            )

        metadata = self.ffmpeg.probe(path)

        streams = metadata.get("streams", [])

        video_streams = [
            stream for stream in streams
            if stream.get("codec_type") == "video"
        ]

        audio_streams = [
            stream for stream in streams
            if stream.get("codec_type") == "audio"
        ]

        if not video_streams:
            raise ValueError(
                "The file does not contain a video stream."
            )

        video = video_streams[0]

        format_info = metadata.get("format", {})

        duration = self._read_number(
            format_info.get("duration")
        )

        if duration is None:

            duration = self._read_number(
                video.get("duration")
            )

        video_information = {

            "codec": video.get("codec_name"),

            "width": video.get("width"),

            "height": video.get("height"),

            "resolution": (
                f"{video.get('width')}x{video.get('height')}"
            ),

            "frame_rate": self._read_frame_rate(
                video.get("avg_frame_rate")
            ),

            "pixel_format": video.get("pix_fmt"),

            "bit_rate": self._read_number(
                video.get("bit_rate")
            )

        }

        audio_information = []

        for audio in audio_streams:

            audio_information.append({

                "codec": audio.get("codec_name"),

                "sample_rate": audio.get("sample_rate"),

                "channels": audio.get("channels"),

                "bit_rate": self._read_number(
                    audio.get("bit_rate")
                )

            })

        return {

            "file_name": path.name,

            "file_path": str(path),

            "file_size_bytes": path.stat().st_size,

            "duration_seconds": duration,

            "format": format_info.get("format_name"),

            "video": video_information,

            "audio_tracks": audio_information,

            "has_audio": len(audio_streams) > 0

        }