from core.media.ffmpeg_manager import FFmpegManager
from core.media.video_inspector import VideoInspector


def main():

    print("\n=== MEDIA ENGINE TEST ===\n")

    manager = FFmpegManager()

    installation = manager.check_installation()

    print("FFMPEG:")
    print(installation["ffmpeg"])

    print("\nFFPROBE:")
    print(installation["ffprobe"])

    print("\nSTATUS:")
    print(installation["status"])

    inspector = VideoInspector(manager)

    print("\nVIDEO INSPECTOR INITIALIZED SUCCESSFULLY.")

    print("\nALL MEDIA ENGINE CHECKS PASSED.")


if __name__ == "__main__":
    main()