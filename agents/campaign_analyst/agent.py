import hashlib
import math
import re

from collections.abc import Mapping
from pathlib import Path

from core.media.source_media_analyzer import SourceMediaAnalyzer
from core.media.whisper_transcriber import WhisperTranscriber
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore


class CampaignAnalyst:

    NAME = "campaign_analyst"

    HOOK_TERMS = {
        "why", "how", "secret", "important", "mistake",
        "never", "always", "discover", "remember",
        "problem", "solution", "because", "however",
        "first", "best", "worst", "surprising"
    }

    def __init__(
        self,
        coordinator: CampaignCoordinator,
        analyzer=None,
        transcriber=None,
    ):

        self.coordinator = coordinator

        self.store = ProductionCoordinatesStore(
            coordinator.database_connections
        )

        self.analyzer = analyzer or SourceMediaAnalyzer()
        self.transcriber = transcriber or WhisperTranscriber()

    # =================================================
    # AGENT REGISTRATION
    # =================================================

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Evaluates campaign requirements, analyzes source videos, "
                "and generates validated Production Coordinates for Agent 3."
            ),
            handler=self.handle_analysis_task
        )

    def submit_analysis_task(self, campaign_id, source_path=None):

        return self.coordinator.submit_agent_task(
            campaign_id=campaign_id,
            agent_name=self.NAME,
            task_type="analyze_campaign",
            payload={
                "campaign_id": campaign_id,
                "source_path": str(source_path) if source_path else None
            }
        )

    # =================================================
    # TASK HANDLER
    # =================================================

    def handle_analysis_task(self, payload):

        campaign_id = payload.get("campaign_id")

        system_campaign_id = payload.get(
            "_system_campaign_id"
        )

        if campaign_id != system_campaign_id:

            raise RuntimeError(
                "Campaign identity verification failed."
            )

        active = self.coordinator.get_active_campaign()

        if active is None or active["campaign_id"] != campaign_id:

            raise RuntimeError(
                "Campaign is not authorized for analysis."
            )

        # STEP 1: Analyze campaign requirements.

        coordinates = self.analyze_campaign(active)

        analysis = coordinates["analysis"]

        requirements_status = analysis["status"]
        analysis["requirements_status"] = requirements_status
        analysis["media_analysis_status"] = "not_run"
        analysis["media_analysis_reason"] = None
        analysis["recommendation_count"] = 0
        analysis["recommendations"] = []

        # STEP 2: Analyze source video only when
        # campaign requirements are valid.

        if analysis["status"] == "ready_for_production":

            source_path = payload.get("source_path")

            if not source_path:

                analysis["status"] = "needs_review"
                analysis["media_analysis_status"] = "needs_review"
                analysis["media_analysis_reason"] = (
                    "A local source video path is required for media analysis."
                )

                analysis["blocking_issues"].append(
                    "A local source video path is required for media analysis."
                )

            else:

                try:
                    resolved_source_path = (
                        Path(source_path)
                        .expanduser()
                        .resolve()
                    )
                    source_path_is_file = resolved_source_path.is_file()
                except (OSError, RuntimeError, TypeError, ValueError):
                    source_path_is_file = False

                if not source_path_is_file:
                    reason = (
                        "The supplied source path is invalid or does not "
                        "point to an accessible file."
                    )
                    analysis["status"] = "needs_review"
                    analysis["media_analysis_status"] = "needs_review"
                    analysis["media_analysis_reason"] = reason
                    analysis["blocking_issues"].append(
                        "Source video path is invalid or unavailable; "
                        "provide an existing local video file."
                    )
                else:
                    try:
                        source_identity_before = self._fingerprint_source(
                            resolved_source_path
                        )
                    except OSError:
                        reason = (
                            "The source video could not be read to verify "
                            "its identity."
                        )
                        analysis["status"] = "needs_review"
                        analysis["media_analysis_status"] = "needs_review"
                        analysis["media_analysis_reason"] = reason
                        analysis["blocking_issues"].append(reason)
                    else:
                        source_disappeared = False
                        try:
                            media_report = self.analyze_source(
                                source_path=resolved_source_path,
                                min_duration_seconds=coordinates["output"][
                                    "min_duration_seconds"
                                ],
                                max_duration_seconds=coordinates["output"][
                                    "max_duration_seconds"
                                ],
                                max_clips=coordinates["output"][
                                    "max_clips_per_source"
                                ],
                            )
                        except FileNotFoundError:
                            try:
                                source_still_exists = (
                                    resolved_source_path.is_file()
                                )
                            except (OSError, RuntimeError, ValueError):
                                source_still_exists = False

                            if source_still_exists:
                                raise

                            source_disappeared = True

                        if source_disappeared:
                            reason = (
                                "The source video became unavailable before "
                                "media analysis could complete."
                            )
                            analysis["status"] = "needs_review"
                            analysis["media_analysis_status"] = "needs_review"
                            analysis["media_analysis_reason"] = reason
                            analysis["blocking_issues"].append(
                                "Source video became unavailable; provide an "
                                "existing local video file and retry."
                            )
                        else:
                            try:
                                source_identity_after = (
                                    self._fingerprint_source(
                                        resolved_source_path
                                    )
                                )
                            except OSError:
                                source_identity_after = None

                            if source_identity_after != source_identity_before:
                                reason = (
                                    "The source video changed during analysis; "
                                    "analysis must be reviewed and repeated."
                                )
                                analysis["status"] = "needs_review"
                                analysis["media_analysis_status"] = "needs_review"
                                analysis["media_analysis_reason"] = reason
                                analysis["blocking_issues"].append(reason)
                            else:
                                recommendation_validation_error = None
                                try:
                                    recommendations = self._validate_recommendations(
                                        media_report["recommendations"],
                                        min_duration_seconds=coordinates["output"][
                                            "min_duration_seconds"
                                        ],
                                        max_duration_seconds=coordinates["output"][
                                            "max_duration_seconds"
                                        ],
                                        max_clips=coordinates["output"][
                                            "max_clips_per_source"
                                        ],
                                        source_duration_seconds=media_report[
                                            "source"
                                        ]["duration_seconds"],
                                    )
                                except ValueError as error:
                                    recommendations = []
                                    recommendation_validation_error = str(error)

                                media_analysis_status = (
                                    "needs_review"
                                    if recommendation_validation_error
                                    else media_report["status"]
                                )
                                media_analysis_reason = (
                                    recommendation_validation_error
                                    or media_report["reason"]
                                )

                                analysis.update({

                                    "media_analysis_status": media_analysis_status,

                                    "media_analysis_reason": media_analysis_reason,

                                    "source_analysis": media_report["source"],

                                    "source_identity": source_identity_before,

                                    "transcription": media_report[
                                        "transcription"
                                    ],

                                    "recommendation_count": len(
                                        recommendations
                                    ),

                                    "recommendations": recommendations,

                                    "review_item_count": media_report[
                                        "review_item_count"
                                    ],

                                    "review_items": media_report[
                                        "review_items"
                                    ],

                                    "research_method": media_report[
                                        "research_method"
                                    ],

                                })

                                if recommendation_validation_error:
                                    analysis["status"] = "needs_review"
                                    analysis["blocking_issues"].append(
                                        "Media recommendations failed validation: "
                                        f"{recommendation_validation_error}"
                                    )

                                if (
                                    media_analysis_status != "completed"
                                    or not recommendations
                                ):

                                    analysis["status"] = "needs_review"

                                    reason = (
                                        media_analysis_reason
                                        or "No suitable clip recommendations were generated."
                                    )

                                    analysis["blocking_issues"].append(
                                        "Media analysis requires review: "
                                        f"{reason}"
                                    )

        if (
            requirements_status != "ready_for_production"
            or analysis["media_analysis_status"] != "completed"
            or not analysis["recommendations"]
        ):
            analysis["status"] = "needs_review"

        # STEP 3: Save Production Coordinates.

        version = self.store.save(
            campaign_id=campaign_id,
            coordinates=coordinates,
            created_by=self.NAME
        )

        # STEP 4: Pause campaign if review is required.

        if analysis["status"] == "needs_review":

            self.coordinator.pause_campaign(campaign_id)

            print(
                "[CAMPAIGN ANALYST] Review required. "
                "Campaign paused."
            )

        report = {

            "campaign_id": campaign_id,

            "coordinates_version": version,

            "status": analysis["status"],

            "unknown_requirements": analysis["unknown_requirements"],

            "blocking_issues": analysis["blocking_issues"],

            "requirements_status": analysis["requirements_status"],

            "media_analysis_status": analysis["media_analysis_status"],

            "media_analysis_reason": analysis["media_analysis_reason"],

            "recommendation_count": analysis.get(
                "recommendation_count", 0
            )

        }

        print("\n[CAMPAIGN ANALYST] Analysis completed.")
        print(f"Status: {report['status']}")
        print(f"Coordinates version: {version}")
        print(
            f"Recommendations: {report['recommendation_count']}"
        )

        return report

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

    def analyze_campaign(self, campaign):

        details = campaign.get("details", {})

        if not isinstance(details, dict):
            details = {}

        unknown = []
        blockers = []

        def read_section(name):

            section = details.get("requirements")

            if not isinstance(section, dict):
                return {}

            value = section.get(name)

            if not isinstance(value, dict):
                return {}

            return value

        def read_value(section, key, label, expected_type):

            value = section.get(key)

            if expected_type == int:

                valid = (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value > 0
                )

            elif expected_type == list:

                valid = (
                    isinstance(value, list)
                    and all(isinstance(item, str) for item in value)
                )

            else:

                valid = isinstance(value, expected_type)

            if not valid:

                unknown.append(label)

                if key not in section or value is None:

                    blockers.append(
                        f"Missing requirement: {label}"
                    )

                else:

                    blockers.append(
                        f"Invalid requirement: {label}"
                    )

                if expected_type == list:
                    return []

                return None

            return value

        # SOURCE AVAILABILITY

        source_available = (
            details.get("source_material_available") is True
        )

        source_reference = details.get(
            "source_material_reference"
        )

        if "source_material_available" not in details:

            unknown.append("Source material availability")

            blockers.append(
                "Source material availability is not confirmed."
            )

        elif not source_available:

            blockers.append(
                "Source material is unavailable or unconfirmed."
            )

        if (
            not isinstance(source_reference, str)
            or not source_reference.strip()
        ):

            source_reference = None

            unknown.append("Source material reference")

            blockers.append(
                "A valid source material reference is required."
            )

        # CAMPAIGN BRIEF

        brief_available = details.get("brief_available")

        if brief_available is not True:

            unknown.append("Campaign brief availability")

            blockers.append(
                "A complete campaign brief is not confirmed."
            )

        # REQUIREMENTS

        output_rules = read_section("output")
        editing_rules = read_section("editing")
        publishing_rules = read_section("publishing")
        submission_rules = read_section("submission")

        if not isinstance(details.get("requirements"), dict):

            unknown.append("Campaign requirements")

            blockers.append(
                "Campaign requirements section is missing."
            )

        # OUTPUT SPECIFICATIONS

        output = {

            "aspect_ratio": read_value(
                output_rules,
                "aspect_ratio",
                "Output aspect ratio",
                str
            ),

            "min_duration_seconds": read_value(
                output_rules,
                "min_duration_seconds",
                "Minimum video duration",
                int
            ),

            "max_duration_seconds": read_value(
                output_rules,
                "max_duration_seconds",
                "Maximum video duration",
                int
            ),

            "resolution": read_value(
                output_rules,
                "resolution",
                "Video resolution",
                str
            ),

            "max_clips_per_source": read_value(
                output_rules,
                "max_clips_per_source",
                "Maximum clips per source",
                int
            )

        }

        minimum = output["min_duration_seconds"]
        maximum = output["max_duration_seconds"]

        if (
            minimum is not None
            and maximum is not None
            and minimum > maximum
        ):

            blockers.append(
                "Minimum duration exceeds maximum duration."
            )

        # EDITING REQUIREMENTS

        editing = {

            "style": read_value(
                editing_rules,
                "style",
                "Editing style",
                str
            ),

            "captions_required": read_value(
                editing_rules,
                "captions_required",
                "Caption requirement",
                bool
            ),

            "hook_required": read_value(
                editing_rules,
                "hook_required",
                "Opening hook requirement",
                bool
            ),

            "cta_required": read_value(
                editing_rules,
                "cta_required",
                "CTA requirement",
                bool
            ),

            "required_text": read_value(
                editing_rules,
                "required_text",
                "Mandatory text",
                list
            ),

            "prohibited_content": read_value(
                editing_rules,
                "prohibited_content",
                "Prohibited content",
                list
            ),

            "music_policy": read_value(
                editing_rules,
                "music_policy",
                "Music policy",
                str
            ),

            "required_effects": read_value(
                editing_rules,
                "required_effects",
                "Required effects",
                list
            )

        }

        # PUBLISHING REQUIREMENTS

        publishing = {

            "platforms": read_value(
                publishing_rules,
                "platforms",
                "Publishing platforms",
                list
            ),

            "caption_required": read_value(
                publishing_rules,
                "caption_required",
                "Publishing caption requirement",
                bool
            ),

            "hashtags_required": read_value(
                publishing_rules,
                "hashtags_required",
                "Hashtag requirement",
                bool
            )

        }

        # SUBMISSION REQUIREMENTS

        submission_method = read_value(
            submission_rules,
            "method",
            "Submission method",
            str
        )

        approval_required = read_value(
            submission_rules,
            "draft_approval_required",
            "Draft approval requirement",
            bool
        )

        if "deadline" not in submission_rules:

            unknown.append("Submission deadline")

        deadline = submission_rules.get("deadline")

        if deadline is not None and not isinstance(deadline, str):

            unknown.append("Submission deadline")

            blockers.append(
                "Invalid submission deadline."
            )

            deadline = None

        submission = {

            "method": submission_method,

            "draft_approval_required": approval_required,

            "deadline": deadline

        }

        # FINAL COORDINATES

        status = (
            "ready_for_production"
            if not unknown and not blockers
            else "needs_review"
        )

        return {

            "schema_version": "1.0",

            "campaign": {

                "campaign_id": campaign["campaign_id"],

                "campaign_key": campaign["campaign_key"],

                "title": campaign["title"],

                "platform": campaign["platform"]

            },

            "source": {

                "reference": source_reference,

                "available": source_available

            },

            "output": output,

            "editing": editing,

            "publishing": publishing,

            "submission": submission,

            "analysis": {

                "status": status,

                "unknown_requirements": sorted(set(unknown)),

                "blocking_issues": sorted(set(blockers))

            }

        }

    # =================================================
    # MEDIA ANALYSIS SETTINGS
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
