from pathlib import Path

from core.media.video_finisher import VideoFinisher
from core.media.video_inspector import VideoInspector


def main():

    print("\n=== VIDEO FINISHER TEST ===\n")

    source = Path(
        "media/output/test_vertical_clip.mp4"
    ).resolve()

    output = Path(
        "media/output/test_finished_clip.mp4"
    ).resolve()

    finisher = VideoFinisher()

    inspector = VideoInspector()

    print("STEP 1: Checking source video.")

    assert source.is_file()

    original = inspector.inspect(source)

    print("PASS: Source video available.")

    print("\nSTEP 2: Adding text overlay.")

    result = finisher.add_text_overlay(

        source_path=source,

        output_path=output,

        text="FOLLOW FOR MORE",

        position="bottom",

        font_size=32,

                color="white",

        box=True,

        overwrite=True

    )
    assert result["status"] == "completed"

    print("PASS: Text overlay generated.")

    print("\nSTEP 3: Verifying output.")

    final_video = inspector.inspect(output)

    assert final_video["video"]["width"] == original["video"]["width"]

    assert final_video["video"]["height"] == original["video"]["height"]

    assert final_video["has_audio"] == original["has_audio"]

    assert output.is_file()

    print("PASS: Resolution preserved.")

    print("PASS: Audio preserved.")

    print("PASS: Exported video verified.")

    print("\n=== FINAL RESULTS ===")

    print("Text: FOLLOW FOR MORE")

    print("Position: Bottom")

    print("Resolution: 360x640")

    print("Audio: Preserved")

    print(f"Output: {output}")

    print("\nALL VIDEO FINISHER TESTS PASSED.")


if __name__ == "__main__":

    main()