from pathlib import Path

from core.media.whisper_transcriber import WhisperTranscriber


def main():

    print("\n=== WHISPER TRANSCRIBER TEST ===")

    audio_path = Path("media/input/transcription_test.wav")

    transcriber = WhisperTranscriber()

    print("\nSTEP 1: Transcribing audio...")

    result = transcriber.transcribe(audio_path)

    print("\nSTEP 2: Results")

    print("Language:", result["language"])
    print("Model:", result["model"])
    print("Audio:", result["audio_path"])
    print("JSON:", result["json_path"])

    print("\nSTEP 3: Transcription")

    for segment in result["segments"]:
        print(
            f'{segment["start_ms"]} ms -> '
            f'{segment["end_ms"]} ms | '
            f'{segment["text"]}'
        )

    print("\nSTEP 4: Complete text")
    print(result["text"])

    print("\n=== TEST COMPLETED ===")


if __name__ == "__main__":
    main()
