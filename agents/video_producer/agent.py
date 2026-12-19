import hashlib
import math
import re

from collections.abc import Mapping
from pathlib import Path

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.source_media_analyzer import SourceMediaAnalyzer
from core.media.whisper_transcriber import WhisperTranscriber


class VideoProducer:

    NAME = "video_producer"

    HOOK_TERMS = {
        "why", "how", "secret", "important", "mistake",
        "never", "always", "discover", "remember",
        "problem", "solution", "because", "however",
        "first", "best", "worst", "surprising"
    }

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.store = ProductionCoordinatesStore(
            coordinator.database_connections
        )
        self.analyzer = SourceMediaAnalyzer()
        self.transcriber = WhisperTranscriber()
        self.project_root = Path(__file__).resolve().parents[2]


    def register(self):
        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Analyzes authorized source videos, identifies suitable "
                "clip moments, and saves validated Production Coordinates."
            ),
            handler=self.handle_task,
        )

    def submit_media_analysis_task(
        self,
        campaign_id,
        source_path,
        source_authorized,
        expected_coordinates_version,
    ):
        return self.coordinator.submit_agent_task(
            campaign_id=campaign_id,
            agent_name=self.NAME,
            task_type="analyze_source_media",
            payload={
                "campaign_id": campaign_id,
                "source_path": str(source_path),
                "source_authorized": source_authorized,
                "expected_coordinates_version": expected_coordinates_version,
            },
        )

    def handle_task(self, payload):
        task_type = payload.get("_system_task_type")
        if task_type != "analyze_source_media":
            raise ValueError(
                f"Unsupported VideoProducer task: {task_type}"
            )
        return self.handle_media_analysis_task(payload)

    def handle_media_analysis_task(self, payload):
        campaign_id = payload.get("campaign_id")

        if campaign_id != payload.get("_system_campaign_id"):
            raise RuntimeError("Campaign identity verification failed.")

        active = self.coordinator.get_active_campaign()
        if active is None or active["campaign_id"] != campaign_id:
            raise RuntimeError("Campaign is not authorized for media analysis.")

        if payload.get("source_authorized") is not True:
            raise PermissionError("Source authorization must be confirmed.")

        expected_version = payload.get("expected_coordinates_version")
        if (
            not isinstance(expected_version, int)
            or isinstance(expected_version, bool)
            or expected_version < 1
        ):
            raise ValueError("A valid expected coordinates version is required.")

        saved = self.store.get_current(campaign_id)
        if (
            saved is None
            or saved.get("campaign_id") != campaign_id
            or saved.get("version_verified") is not True
            or saved.get("version") != expected_version
        ):
            raise RuntimeError("Production Coordinates version mismatch.")

        coordinates = saved["coordinates"]
        analysis = coordinates["analysis"]

        if (
            analysis.get("requirements_status") != "ready_for_production"
            or analysis.get("unknown_requirements")
            or analysis.get("blocking_issues")
        ):
            raise RuntimeError(
                "Campaign requirements must be ready before media analysis."
            )

        if coordinates["source"].get("available") is not True:
            raise RuntimeError("Campaign source material is unavailable.")

        source = Path(payload["source_path"]).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Source video not found: {source}")

        identity_before = self._fingerprint_source(source)
        output = coordinates["output"]

        result = self.analyze_source(
            source,
            min_duration_seconds=output["min_duration_seconds"],
            max_duration_seconds=output["max_duration_seconds"],
            max_clips=output["max_clips_per_source"],
        )

        identity_after = self._fingerprint_source(source)
        if (
            identity_before["sha256"] != identity_after["sha256"]
            or identity_before["size_bytes"] != identity_after["size_bytes"]
        ):
            raise RuntimeError("Source video changed during media analysis.")

        recommendations = result.get("recommendations", [])
        source_analysis = result.get("source")

        duration = (
            source_analysis.get("duration_seconds")
            if isinstance(source_analysis, dict)
            else None
        )

        self._validate_recommendations(
            recommendations,
            min_duration_seconds=output["min_duration_seconds"],
            max_duration_seconds=output["max_duration_seconds"],
            max_clips=output["max_clips_per_source"],
            source_duration_seconds=duration,
        )

        media_status = result.get("status")
        if media_status not in ("completed", "needs_review"):
            raise RuntimeError("VideoProducer returned an invalid analysis status.")

        if not recommendations:
            media_status = "needs_review"

        media_analysis = {
            "media_analysis_status": media_status,
            "media_analysis_reason": result.get("reason"),
            "source_analysis": source_analysis,
            "source_identity": identity_after,
            "transcription": result.get("transcription"),
            "recommendation_count": len(recommendations),
            "recommendations": recommendations,
            "review_item_count": result.get("review_item_count", 0),
            "review_items": result.get("review_items", []),
            "research_method": result.get("research_method"),
        }

        new_version = self.store.update_media_analysis(
            campaign_id,
            expected_version,
            media_analysis,
            created_by=self.NAME,
        )

        return {
            "campaign_id": campaign_id,
            "coordinates_version": new_version,
            "status": (
                "ready_for_production"
                if media_status == "completed"
                else "needs_review"
            ),
            "media_analysis_status": media_status,
            "media_analysis_reason": result.get("reason"),
            "recommendation_count": len(recommendations),
        }

    @staticmethod

    def _validate_recommendations(
        recommendations,
        min_duration_seconds=None,
        max_duration_seconds=None,
        max_clips=None,
        source_duration_seconds=None,
    ):

        if not isinstance(recommendations, list):
            raise ValueError("Invalid recommendations: expected a list.")

        if max_clips is not None and len(recommendations) > max_clips:
            raise ValueError("Recommendations exceed the maximum clip count.")

        if source_duration_seconds is not None and (
            isinstance(source_duration_seconds, bool)
            or not isinstance(source_duration_seconds, (int, float))
            or not math.isfinite(source_duration_seconds)
            or source_duration_seconds <= 0
        ):
            raise ValueError("Invalid source video duration.")

        for index, recommendation in enumerate(recommendations, start=1):

            if not isinstance(recommendation, dict):
                raise ValueError(
                    f"Invalid structure for recommendation {index}."
                )

            start = recommendation.get("start_seconds")
            duration = recommendation.get("duration_seconds")

            if (
                isinstance(start, bool)
                or not isinstance(start, (int, float))
                or not math.isfinite(start)
                or start < 0
            ):
                raise ValueError(
                    f"Invalid start time for recommendation {index}."
                )

            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not math.isfinite(duration)
                or duration <= 0
            ):
                raise ValueError(
                    f"Invalid duration for recommendation {index}."
                )

            if (
                min_duration_seconds is not None
                and duration < min_duration_seconds
            ):
                raise ValueError(
                    f"Recommendation {index} is shorter than the campaign minimum."
                )

            if (
                max_duration_seconds is not None
                and duration > max_duration_seconds
            ):
                raise ValueError(
                    f"Recommendation {index} exceeds the campaign maximum duration."
                )

            calculated_end = start + duration

            if (
                source_duration_seconds is not None
                and calculated_end > source_duration_seconds
            ):
                raise ValueError(
                    f"Recommendation {index} ends beyond the source video duration."
                )

            end = recommendation.get("end_seconds")

            if end is not None and (
                isinstance(end, bool)
                or not isinstance(end, (int, float))
                or not math.isfinite(end)
                or end <= start
                or (
                    source_duration_seconds is not None
                    and end > source_duration_seconds
                )
                or not math.isclose(
                    end,
                    calculated_end,
                    rel_tol=1e-6,
                    abs_tol=1e-3,
                )
            ):
                raise ValueError(
                    f"Invalid end time for recommendation {index}."
                )

        return recommendations

    @staticmethod
    def _fingerprint_source(source_path):

        path = Path(source_path).expanduser().resolve()
        digest = hashlib.sha256()
        size_bytes = 0

        with path.open("rb") as source_file:
            while True:
                chunk = source_file.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                size_bytes += len(chunk)

        return {
            "path": str(path),
            "sha256": digest.hexdigest(),
            "size_bytes": size_bytes,
        }

    # =================================================
    # CAMPAIGN REQUIREMENTS ANALYSIS
    # =================================================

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
                or (
                    isinstance(value, float)
                    and not math.isfinite(value)
                )
                or value < 0
            ):

                raise ValueError(
                    f"{name} must be a valid non-negative number."
                )

        if min_duration_seconds <= 0:

            raise ValueError(
                "Minimum duration must be positive."
            )

        if max_duration_seconds < min_duration_seconds:

            raise ValueError(
                "Maximum duration cannot be below minimum duration."
            )

        if (
            isinstance(max_clips, bool)
            or not isinstance(max_clips, int)
            or max_clips <= 0
        ):

            raise ValueError(
                "Maximum clips must be a positive integer."
            )

    # =================================================
    # TRANSCRIPTION NORMALIZATION
    # =================================================

    @staticmethod
    def _normalize_segments(transcription):

        if not isinstance(transcription, Mapping):
            raise ValueError("transcription must be a mapping.")

        normalized = []

        if "segments" not in transcription:
            return normalized

        try:
            segments = iter(transcription["segments"])
        except TypeError as error:
            raise ValueError("segments must be iterable.") from error

        for item in segments:

            if not isinstance(item, Mapping):
                continue

            start = item.get("start_ms")
            end = item.get("end_ms")
            text = item.get("text", "")

            if (
                isinstance(start, bool)
                or not isinstance(start, (int, float))
                or isinstance(end, bool)
                or not isinstance(end, (int, float))
            ):

                continue

            if (
                isinstance(start, float)
                and not math.isfinite(start)
            ) or (
                isinstance(end, float)
                and not math.isfinite(end)
            ):

                continue

            if start < 0 or end <= start:
                continue

            if not isinstance(text, str):
                continue

            text = text.strip()

            if not text:
                continue

            normalized.append({

                "start_seconds": start / 1000,

                "end_seconds": end / 1000,

                "text": text

            })

        return sorted(
            normalized,
            key=lambda item: item["start_seconds"]
        )

    # =================================================
    # SPEECH GROUPING
    # =================================================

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

            gap = segment_start - current_end

            proposed_end = max(
                current_end,
                segment_end
            )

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

    # =================================================
    # CANDIDATE SCORING
    # =================================================

    def _score_candidate(self, text, duration):

        words = re.findall(
            r"\b[\w']+\b",
            text.lower()
        )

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

            reasons.append(
                "Contains enough speech to provide context."
            )

        if 15 <= duration <= 60:

            reasons.append(
                "Duration is suitable for a short-form clip."
            )

        if not reasons:

            reasons.append(
                "Contains a usable speech segment within the duration limits."
            )

        # Transparent heuristic score.
        # This is not an AI quality prediction.

        score = min(
            100,
            40 + min(len(words), 30) + len(hook_matches) * 5
        )

        return score, reasons

    # =================================================
    # VISUAL EVIDENCE SELECTION
    # =================================================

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

                    "path": str(path),

                    "estimated_timestamp_seconds": round(
                        estimated_time, 2
                    )

                })

        return selected

    # =================================================
    # SOURCE VIDEO ANALYSIS
    # =================================================

    def analyze_source(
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

        # STEP 1: Inspect source video and extract audio/frames.

        media = self.analyzer.analyze(
            source_path,
            frame_interval_seconds=frame_interval_seconds,
            max_frames=max_frames,
        )

        source_duration = media["source"]["duration_seconds"]

        # STEP 2: Check audio availability.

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

                "research_method": (
                    "timestamped_transcription_and_heuristics"
                )

            }

        # STEP 3: Transcribe audio.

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

                "research_method": (
                    "timestamped_transcription_and_heuristics"
                )

            }

        # STEP 4: Group nearby speech segments.

        groups = self._group_segments(
            segments,
            max_duration_seconds,
            max_gap_seconds,
        )

        recommendations = []
        review_items = []

        # STEP 5: Generate clip recommendations.

        for group in groups:

            start = min(
                item["start_seconds"]
                for item in group
            )

            end = max(
                item["end_seconds"]
                for item in group
            )

            duration = end - start

            text = " ".join(
                item["text"]
                for item in group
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

                    "review_status": "needs_review"

                })

                continue

            if duration < min_duration_seconds:
                continue

            score, reasons = self._score_candidate(
                text,
                duration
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

                "visual_analysis_status": (
                    "frames_extracted_not_interpreted"
                )

            })

        # STEP 6: Rank recommendations.

        recommendations.sort(
            key=lambda item: (
                item["score"],
                item["duration_seconds"]
            ),
            reverse=True,
        )

        recommendations = recommendations[:max_clips]

        # STEP 7: Determine media-analysis result.

        if review_items:

            status = "needs_review"

            reason = (
                "Some speech sections require manual review."
            )

        elif recommendations:

            status = "completed"

            reason = None

        else:

            status = "needs_review"

            reason = (
                "No speech sections met the requested duration limits."
            )

        return {

            "status": status,

            "reason": reason,

            "source": media["source"],

            "transcription": {

                "language": transcription.get("language"),

                "model": transcription.get("model"),

                "text": transcription.get("text", "")

            },

            "recommendation_count": len(recommendations),

            "recommendations": recommendations,

            "review_item_count": len(review_items),

            "review_items": review_items,

            "research_method": (
                "timestamped_transcription_and_heuristics"
            )

        }
