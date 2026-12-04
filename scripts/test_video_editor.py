from pathlib import Path

from core.media.ffmpeg_manager import FFmpegManager
from core.media.video_inspector import VideoInspector
from core.media.video_editor import VideoEditor


def main():

    print("\n=== VIDEO EDITOR TEST ===\n")

    manager = FFmpegManager()

    inspector = VideoInspector(manager)

    editor = VideoEditor(manager)

    source = Path("media/input/test_source.mp4").resolve()

    output = Path(
        "media/output/test_vertical_clip.mp4"
    ).resolve()

    source.parent.mkdir(parents=True, exist_ok=True)

    output.parent.mkdir(parents=True, exist_ok=True)

    # STEP 1: Generate synthetic source video.

    print("STEP 1: Generating test video...")

    manager.run([

        "-y",

        "-f", "lavfi",

        "-i", "testsrc2=size=640x360:rate=24",

        "-f", "lavfi",

        "-i", "sine=frequency=1000:sample_rate=44100",

        "-t", "8",

        "-c:v", "libx264",

        "-preset", "ultrafast",

        "-pix_fmt", "yuv420p",

        "-c:a", "aac",

        "-shortest",

        str(source)

    ])

    assert source.exists()

    print("PASS: Synthetic source created.")

    # STEP 2: Inspect original video.

    print("\nSTEP 2: Inspecting source video...")

    source_info = inspector.inspect(source)

    assert source_info["duration_seconds"] >= 7.9

    assert source_info["has_audio"] is True

    print(
        f"Source duration: "
        f"{source_info['duration_seconds']:.2f} seconds"
    )

    print(
        f"Source resolution: "
        f"{source_info['video']['resolution']}"
    )

    print("PASS: Source inspection successful.")

    # STEP 3: Extract and reframe a segment.

    print("\nSTEP 3: Creating vertical clip...")

    result = editor.create_clip(

        source_path=source,

        output_path=output,

        start_seconds=1,

        duration_seconds=4,

        width=360,

        height=640,

        overwrite=True

    )

    assert result["status"] == "completed"

    # STEP 4: Verify exported clip.

    print("\nSTEP 4: Verifying exported clip...")

    clip_info = inspector.inspect(output)

    assert clip_info["video"]["width"] == 360

    assert clip_info["video"]["height"] == 640

    assert 3.8 <= clip_info["duration_seconds"] <= 4.2

    assert clip_info["has_audio"] is True

    print("PASS: Vertical format verified.")

    print("PASS: Duration verified.")

    print("PASS: Audio preserved.")

    print("\n=== FINAL RESULTS ===")

    print("Source video: 640x360")

    print("Exported video: 360x640")

    print("Clip duration: 4 seconds")

    print("Audio: Preserved")

    print(f"Output: {output}")

    print("\nALL VIDEO EDITOR TESTS PASSED.")


if __name__ == "__main__":
    main()