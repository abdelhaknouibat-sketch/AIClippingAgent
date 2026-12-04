from pathlib import Path

from core.media.source_media_analyzer import SourceMediaAnalyzer
from core.media.whisper_transcriber import WhisperTranscriber


def main():

    print("\n=== MEDIA ANALYSIS + TRANSCRIPTION TEST ===")

    source = Path("media/input/transcription_video.mp4")

    analyzer = SourceMediaAnalyzer()
    transcriber = WhisperTranscriber()

    print("\nSTEP 1: Analyze source video")

    media = analyzer.analyze(source)

    print("Audio extracted:", media["audio"]["available"])
    print("Frames extracted:", media["visual"]["frame_count"])

    assert media["audio"]["available"]

    print("\nSTEP 2: Transcribe extracted audio")

    transcription = transcriber.transcribe(
        media["audio"]["path"]
    )

    print("Language:", transcription["language"])
    print("Model:", transcription["model"])

    print("\nSTEP 3: Transcription")

    print(transcription["text"])

    print("\nSTEP 4: Integration checks")

    assert transcription["language"]
    assert transcription["json_path"]
    assert Path(transcription["json_path"]).is_file()

    print("PASS: Video analysis")
    print("PASS: Audio extraction")
    print("PASS: Whisper transcription")
    print("PASS: Component integration")

    print("\n=== INTEGRATION TEST PASSED ===")


if __name__ == "__main__":
    main()
