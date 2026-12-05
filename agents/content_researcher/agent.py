import math
import re

from core.media.source_media_analyzer import SourceMediaAnalyzer
from core.media.whisper_transcriber import WhisperTranscriber


class ContentResearcherAgent:

    NAME = "content_researcher"

    HOOK_TERMS = {
        "why", "how", "secret", "important", "mistake",
        "never", "always", "discover", "remember",
        "problem", "solution", "because", "however",
        "first", "best", "worst", "surprising"
    }

    def __init__(self, analyzer=None, transcriber=None):

        self.analyzer = analyzer or SourceMediaAnalyzer()
        self.transcriber = transcriber or WhisperTranscriber()

    @staticmethod
    def _validate_settings(
        min_duration_seconds,
        max_duration_seconds,
        max_clips,
        max_gap_seconds,
    ):

        for value, name in [
            (min_duration_seconds, "Minimum duration"),
            (max_duration_seconds, "Maximum duration"),
            (max_gap_seconds, "Maximum speech gap"),
        ]:

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f"{name} must be a valid non-negative number.")

        if min_duration_seconds <= 0:
            raise ValueError("Minimum duration must be positive.")

        if max_duration_seconds < min_duration_seconds:
            raise ValueError("Maximum duration cannot be below minimum duration.")

        if (
            isinstance(max_clips, bool)
            or not isinstance(max_clips, int)
            or max_clips <= 0
        ):
            raise ValueError("Maximum clips must be a positive integer.")

    @staticmethod
    def _normalize_segments(transcription):

        normalized = []

        for item in transcription.get("segments", []):

            start = item.get("start_ms")
            end = item.get("end_ms")
            text = item.get("text", "").strip()

            if (
                isinstance(start, bool)
                or not isinstance(start, (int, float))
                or isinstance(end, bool)
                or not isinstance(end, (int, float))
                or not text
            ):
                continue

            if start < 0 or end <= start:
                continue

            normalized.append({
                "start_seconds": start / 1000,
                "end_seconds": end / 1000,
                "text": text,
            })

        return sorted(
            normalized,
            key=lambda item: item["start_seconds"]
        )

    def _group_segments(
        self,
        segments,
        max_duration_seconds,
        max_gap_seconds,
    ):

        groups = []
        current = []
        current_start = None
        current_end = None

        for segment in segments:

            segment_start = segment["start_seconds"]
            segment_end = segment["end_seconds"]

            if not current:

                current = [segment]
                current_start = segment_start
                current_end = segment_end
                continue

            # Measure the gap from the furthest end in the group.
            gap = segment_start - current_end

            # Account for nested and overlapping segments.
            proposed_end = max(current_end, segment_end)

            proposed_duration = proposed_end - current_start

            if (
                gap <= max_gap_seconds
                and proposed_duration <= max_duration_seconds
            ):

                current.append(segment)
                current_end = proposed_end

            else:

                groups.append(current)

                current = [segment]
                current_start = segment_start
                current_end = segment_end

        if current:
            groups.append(current)

        return groups

    def _score_candidate(self, text, duration):

        words = re.findall(r"\b[\w']+\b", text.lower())

        if not words:
            return 0, []

        reasons = []

        hook_matches = sorted(
            set(words).intersection(self.HOOK_TERMS)
        )

        if hook_matches:
            reasons.append(
                "Contains potentially engaging language: "
                + ", ".join(hook_matches[:4])
            )

        if len(words) >= 12:
            reasons.append("Contains enough speech to provide context.")

        if 15 <= duration <= 60:
            reasons.append("Duration is suitable for a short-form clip.")

        if not reasons:
            reasons.append(
                "Contains a usable speech segment within the duration limits."
            )

        # Transparent heuristic score, not an AI quality prediction.
        score = min(100, 40 + min(len(words), 30) + len(hook_matches) * 5)

        return score, reasons

    @staticmethod
    def _frames_for_candidate(
        frame_paths,
        source_duration,
        start_seconds,
        end_seconds,
    ):

        if not frame_paths or source_duration <= 0:
            return []

        selected = []

        for index, path in enumerate(frame_paths):

            estimated_time = (
                index * source_duration / len(frame_paths)
            )

            if start_seconds <= estimated_time <= end_seconds:

                selected.append({
                    "path": path,
                    "estimated_timestamp_seconds": round(
                        estimated_time, 2
                    ),
                })

        return selected

    def analyze(
        self,
        source_path,
        min_duration_seconds=10,
        max_duration_seconds=60,
        max_clips=5,
        max_gap_seconds=2.0,
        frame_interval_seconds=5,
        max_frames=30,
    ):

        self._validate_settings(
            min_duration_seconds,
            max_duration_seconds,
            max_clips,
            max_gap_seconds,
        )

        # STEP 1: Inspect video and extract audio and frames.

        media = self.analyzer.analyze(
            source_path,
            frame_interval_seconds=frame_interval_seconds,
            max_frames=max_frames,
        )

        source_duration = media["source"]["duration_seconds"]

        # STEP 2: Transcribe extracted audio.

        if not media["audio"]["available"]:

            return {
                "status": "needs_review",
                "reason": "Source video has no audio track.",
                "source": media["source"],
                "transcription": None,
                "recommendation_count": 0,
                "recommendations": [],
                "review_item_count": 0,
                "review_items": [],
                "research_method": "timestamped_transcription_and_heuristics",
            }

        transcription = self.transcriber.transcribe(
            media["audio"]["path"]
        )

        segments = self._normalize_segments(transcription)

        if not segments:

            return {
                "status": "needs_review",
                "reason": "No usable speech segments were detected.",
                "source": media["source"],
                "transcription": transcription,
                "recommendation_count": 0,
                "recommendations": [],
                "review_item_count": 0,
                "review_items": [],
                "research_method": "timestamped_transcription_and_heuristics",
            }

        # STEP 3: Group nearby speech segments.

        groups = self._group_segments(
            segments,
            max_duration_seconds,
            max_gap_seconds,
        )

        recommendations = []
        review_items = []

        # STEP 4: Build candidate clip recommendations.

        for group in groups:

            start = min(
                item["start_seconds"] for item in group
            )

            end = max(
                item["end_seconds"] for item in group
            )

            duration = end - start

            text = " ".join(
                item["text"] for item in group
            ).strip()

            if duration > max_duration_seconds:

                review_items.append({
                    "start_seconds": round(start, 3),
                    "end_seconds": round(end, 3),
                    "duration_seconds": round(duration, 3),
                    "transcript": text,
                    "reason": (
                        "Speech group exceeds the maximum clip duration. "
                        "Manual review is required to find natural editing boundaries."
                    ),
                    "review_status": "needs_review",
                })

                continue

            if duration < min_duration_seconds:
                continue

            score, reasons = self._score_candidate(
                text,
                duration,
            )

            visual_evidence = self._frames_for_candidate(
                media["visual"]["frame_paths"],
                source_duration,
                start,
                end,
            )

            recommendations.append({

                "start_seconds": round(start, 3),

                "end_seconds": round(end, 3),

                "duration_seconds": round(duration, 3),

                "transcript": text,

                "score": score,

                "reasons": reasons,

                "visual_evidence": visual_evidence,

                "visual_analysis_status": "frames_extracted_not_interpreted",

            })

        # STEP 5: Rank recommendations.

        recommendations.sort(
            key=lambda item: (
                item["score"],
                item["duration_seconds"]
            ),
            reverse=True,
        )

        recommendations = recommendations[:max_clips]

        return {

            "status": (
                "needs_review"
                if review_items
                else "completed"
                if recommendations
                else "needs_review"
            ),

            "reason": (
                "Some speech sections require manual review."
                if review_items
                else None
                if recommendations
                else "No speech sections met the requested duration limits."
            ),

            "source": media["source"],

            "transcription": {
                "language": transcription["language"],
                "model": transcription["model"],
                "text": transcription["text"],
            },

            "recommendation_count": len(recommendations),

            "recommendations": recommendations,

            "review_item_count": len(review_items),

            "review_items": review_items,

            "research_method": "timestamped_transcription_and_heuristics",

        }
