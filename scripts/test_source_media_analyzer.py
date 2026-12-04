from pathlib import Path

from core.media.source_media_analyzer import SourceMediaAnalyzer


def main():

    print("\n=== SOURCE MEDIA ANALYZER TEST ===")

    source = Path("media/input/test_source.mp4")

    analyzer = SourceMediaAnalyzer()

    print("\nSTEP 1: Analyzing source video...")

    result = analyzer.analyze(
        source_path=source,
        frame_interval_seconds=2,
        max_frames=10,
    )

    print("\nSTEP 2: Source information")

    print("Duration:", result["source"]["duration_seconds"])
    print("Resolution:", result["source"]["video"]["resolution"])
    print("Audio available:", result["audio"]["available"])

    print("\nSTEP 3: Extracted audio")

    if result["audio"]["available"]:
        audio_path = Path(result["audio"]["path"])

        assert audio_path.is_file()
        print("Audio file:", audio_path)
        print("Sample rate:", result["audio"]["sample_rate"])
        print("Channels:", result["audio"]["channels"])

    print("\nSTEP 4: Extracted video frames")

    assert result["visual"]["frame_count"] > 0
    assert result["visual"]["frame_count"] <= 10

    for frame in result["visual"]["frame_paths"]:
        assert Path(frame).is_file()
        print("Frame:", frame)

    print("\nSTEP 5: Final checks")

    assert result["status"] == "completed"
    assert result["job_id"]

    print("PASS: Source inspection")
    print("PASS: Audio extraction")
    print("PASS: Frame extraction")
    print("PASS: Structured results")

    print("\n=== ALL SOURCE MEDIA ANALYZER TESTS PASSED ===")


if __name__ == "__main__":
    main()
