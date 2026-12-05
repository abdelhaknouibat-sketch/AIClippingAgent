from pathlib import Path

from agents.content_researcher.agent import ContentResearcherAgent


def main():

    print("\n=== CONTENT RESEARCHER INTEGRATION TEST ===")

    source = Path("media/input/transcription_video.mp4")

    if not source.is_file():
        raise FileNotFoundError(source)

    agent = ContentResearcherAgent()

    print("\nSTEP 1: Analyse source video and audio")

    result = agent.analyze(
        source_path=source,
        min_duration_seconds=10,
        max_duration_seconds=60,
        max_clips=5,
    )

    print("\nSTEP 2: Check research results")

    assert result["status"] == "completed", result["reason"]
    assert result["transcription"]["text"]
    assert result["recommendation_count"] > 0

    print("Source inspection: PASS")
    print("Speech transcription: PASS")
    print("Clip recommendations: PASS")

    print("\nSTEP 3: Inspect recommendations")

    for index, clip in enumerate(result["recommendations"], 1):

        assert clip["start_seconds"] >= 0
        assert clip["end_seconds"] > clip["start_seconds"]
        assert 10 <= clip["duration_seconds"] <= 60
        assert clip["transcript"]
        assert isinstance(clip["visual_evidence"], list)

        print(f"\nRecommendation {index}")
        print(f"Start: {clip['start_seconds']} seconds")
        print(f"End: {clip['end_seconds']} seconds")
        print(f"Duration: {clip['duration_seconds']} seconds")
        print(f"Score: {clip['score']}/100")
        print(f"Transcript: {clip['transcript']}")
        print(f"Visual frames attached: {len(clip['visual_evidence'])}")

    print("\n=== CONTENT RESEARCHER TEST PASSED ===")


if __name__ == "__main__":
    main()
