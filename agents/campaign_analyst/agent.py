import hashlib
import math
import re
from collections.abc import Mapping
from pathlib import Path

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.source_media_analyzer import SourceMediaAnalyzer
from core.media.whisper_transcriber import WhisperTranscriber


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
        self.analyzer = analyzer
        self.transcriber = transcriber

    # =================================================
    # AGENT REGISTRATION
    # =================================================

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Evaluates campaign requirements, analyzes authorized "
                "source media, and creates validated Production Coordinates."
            ),
            handler=self.handle_task
        )

    def submit_analysis_task(
        self,
        campaign_id,
        source_path=None,
        source_authorized=False,
    ):
        payload = {"campaign_id": campaign_id}
        if source_path is not None:
            payload.update({
                "source_path": str(source_path),
                "source_authorized": source_authorized,
            })

        return self.coordinator.submit_agent_task(
            campaign_id=campaign_id,
            agent_name=self.NAME,
            task_type="analyze_campaign",
            payload=payload,
        )
    # =================================================
    # TASK HANDLER
    # =================================================
    def handle_task(self, payload):

        task_type = payload.get("_system_task_type")

        if task_type == "analyze_campaign":
            return self.handle_analysis_task(payload)

        raise ValueError(
            f"Unsupported Campaign Analyst task: {task_type}"
        )

    def handle_analysis_task(self, payload):

        campaign_id = payload.get("campaign_id")
        system_campaign_id = payload.get("_system_campaign_id")

        if campaign_id != system_campaign_id:
            raise RuntimeError("Campaign identity verification failed.")

        active = self.coordinator.get_active_campaign()

        if active is None or active["campaign_id"] != campaign_id:
            raise RuntimeError("Campaign is not authorized for analysis.")

        coordinates = self.analyze_campaign(active)
        analysis = coordinates["analysis"]

        requirements_status = analysis["status"]
        analysis["requirements_status"] = requirements_status
        analysis["media_analysis_status"] = "not_run"
        analysis["media_analysis_reason"] = None
        analysis["recommendation_count"] = 0
        analysis["recommendations"] = []
        analysis["status"] = "needs_review"

        version = self.store.save(
            campaign_id=campaign_id,
            coordinates=coordinates,
            created_by=self.NAME
        )

        if requirements_status != "ready_for_production":
            self.coordinator.pause_campaign(campaign_id)
            print("[CAMPAIGN ANALYST] Requirements need review. Campaign paused.")
            return self._analysis_report(
                campaign_id,
                version,
                analysis,
                requirements_status,
            )

        source_path = payload.get("source_path")
        if source_path is None:
            return self._analysis_report(
                campaign_id,
                version,
                analysis,
                requirements_status,
            )
        if not isinstance(source_path, str) or not source_path.strip():
            return self._save_media_failure(
                campaign_id,
                version,
                "Authorized source video path was not provided.",
                analysis,
            )

        if payload.get("source_authorized") is not True:
            return self._save_media_failure(
                campaign_id,
                version,
                "Source authorization must be confirmed.",
                analysis,
            )

        try:
            media_report = self.analyze_source(
                source_path,
                min_duration_seconds=coordinates["output"]["min_duration_seconds"],
                max_duration_seconds=coordinates["output"]["max_duration_seconds"],
                max_clips=coordinates["output"]["max_clips_per_source"],
            )
        except (FileNotFoundError, OSError, RuntimeError, TimeoutError, ValueError, TypeError, KeyError) as error:
            return self._save_media_failure(
                campaign_id,
                version,
                str(error),
                analysis,
            )

        recommendations = media_report["recommendations"]
        source_record = media_report["source_analysis"]
        media_status = media_report["status"]
        update = {
            "media_analysis_status": media_status,
            "media_analysis_reason": media_report["reason"],
            "source_analysis": source_record,
            "source_identity": media_report["source_identity"],
            "transcription": media_report["transcription"],
            "recommendation_count": len(recommendations),
            "recommendations": recommendations,
            "review_item_count": media_report["review_item_count"],
            "review_items": media_report["review_items"],
            "research_method": "timestamped_transcription_and_heuristics",
        }
        version = self.store.update_media_analysis(
            campaign_id,
            version,
            update,
            created_by=self.NAME,
        )
        saved = self.store.get_current(campaign_id)
        final_analysis = saved["coordinates"]["analysis"]

        if final_analysis["status"] != "ready_for_production":
            self.coordinator.pause_campaign(campaign_id)

        report = {
            "campaign_id": campaign_id,
            "coordinates_version": version,
            "status": final_analysis["status"],
            "unknown_requirements": final_analysis["unknown_requirements"],
            "blocking_issues": final_analysis["blocking_issues"],
            "requirements_status": requirements_status,
            "media_analysis_status": final_analysis["media_analysis_status"],
            "media_analysis_reason": final_analysis["media_analysis_reason"],
            "recommendation_count": final_analysis["recommendation_count"],
        }

        print("\n[CAMPAIGN ANALYST] Requirements and source analysis completed.")
        print(f"Requirements: {requirements_status}")
        print(f"Media analysis: {final_analysis['media_analysis_status']}")
        print(f"Coordinates version: {version}")

        return report

    @staticmethod
    def _analysis_report(campaign_id, version, analysis, requirements_status):
        return {
            "campaign_id": campaign_id,
            "coordinates_version": version,
            "status": analysis["status"],
            "unknown_requirements": analysis["unknown_requirements"],
            "blocking_issues": analysis["blocking_issues"],
            "requirements_status": requirements_status,
            "media_analysis_status": analysis["media_analysis_status"],
            "media_analysis_reason": analysis["media_analysis_reason"],
            "recommendation_count": analysis["recommendation_count"],
        }

    def _save_media_failure(self, campaign_id, version, reason, analysis):
        update = {
            "media_analysis_status": "needs_review",
            "media_analysis_reason": reason,
            "recommendation_count": 0,
            "recommendations": [],
            "review_item_count": 0,
            "review_items": [],
            "research_method": "timestamped_transcription_and_heuristics",
        }
        new_version = self.store.update_media_analysis(
            campaign_id,
            version,
            update,
            created_by=self.NAME,
        )
        self.coordinator.pause_campaign(campaign_id)
        saved = self.store.get_current(campaign_id)
        return self._analysis_report(
            campaign_id,
            new_version,
            saved["coordinates"]["analysis"],
            analysis["requirements_status"],
        )

    @staticmethod
    def _validate_settings(
        min_duration_seconds,
        max_duration_seconds,
        max_clips,
        max_gap_seconds,
    ):
        for value, name in (
            (min_duration_seconds, "Minimum duration"),
            (max_duration_seconds, "Maximum duration"),
            (max_gap_seconds, "Maximum speech gap"),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or (isinstance(value, float) and not math.isfinite(value))
                or value < 0
            ):
                raise ValueError(
                    f"{name} must be a valid non-negative number."
                )
        if min_duration_seconds <= 0:
            raise ValueError("Minimum duration must be positive.")
        if max_duration_seconds < min_duration_seconds:
            raise ValueError(
                "Maximum duration cannot be below minimum duration."
            )
        if (
            isinstance(max_clips, bool)
            or not isinstance(max_clips, int)
            or max_clips <= 0
        ):
            raise ValueError("Maximum clips must be a positive integer.")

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
            if min_duration_seconds is not None and duration < min_duration_seconds:
                raise ValueError(
                    f"Recommendation {index} is shorter than the campaign minimum."
                )
            if max_duration_seconds is not None and duration > max_duration_seconds:
                raise ValueError(
                    f"Recommendation {index} exceeds the campaign maximum duration."
                )
            calculated_end = start + duration
            if source_duration_seconds is not None and calculated_end > source_duration_seconds:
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
    def _normalize_segments(transcription):
        if not isinstance(transcription, Mapping):
            raise ValueError("transcription must be a mapping.")
        if "segments" not in transcription:
            return []
        try:
            segments = iter(transcription["segments"])
        except TypeError as error:
            raise ValueError("segments must be iterable.") from error
        normalized = []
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
                or (isinstance(start, float) and not math.isfinite(start))
                or (isinstance(end, float) and not math.isfinite(end))
                or start < 0
                or end <= start
                or not isinstance(text, str)
                or not text.strip()
            ):
                continue
            try:
                start_seconds = start / 1000
                end_seconds = end / 1000
            except OverflowError:
                continue
            if not math.isfinite(start_seconds) or not math.isfinite(end_seconds):
                continue
            normalized.append({
                "start_seconds": start_seconds,
                "end_seconds": end_seconds,
                "text": text.strip(),
            })
        return sorted(normalized, key=lambda item: item["start_seconds"])

    def _group_segments(self, segments, max_duration_seconds, max_gap_seconds):
        groups = []
        current = []
        current_start = None
        current_end = None
        for segment in segments:
            start = segment["start_seconds"]
            end = segment["end_seconds"]
            if not current:
                current = [segment]
                current_start = start
                current_end = end
                continue
            proposed_end = max(current_end, end)
            if (
                start - current_end <= max_gap_seconds
                and proposed_end - current_start <= max_duration_seconds
            ):
                current.append(segment)
                current_end = proposed_end
            else:
                groups.append(current)
                current = [segment]
                current_start = start
                current_end = end
        if current:
            groups.append(current)
        return groups

    def _score_candidate(self, text, duration):
        words = re.findall(r"\b[\w']+\b", text.lower())
        if not words:
            return 0, []
        reasons = []
        hook_matches = sorted(set(words).intersection(self.HOOK_TERMS))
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
        return min(100, 40 + min(len(words), 30) + len(hook_matches) * 5), reasons

    @staticmethod
    def _frames_for_candidate(
        frame_paths,
        source_duration,
        start_seconds,
        end_seconds,
    ):
        if not frame_paths or source_duration <= 0:
            return []
        return [
            {
                "path": str(path),
                "estimated_timestamp_seconds": round(
                    index * source_duration / len(frame_paths), 2
                ),
            }
            for index, path in enumerate(frame_paths)
            if start_seconds
            <= index * source_duration / len(frame_paths)
            <= end_seconds
        ]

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
        source = Path(source_path).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Source video not found: {source}")
        if self.analyzer is None:
            self.analyzer = SourceMediaAnalyzer()
        identity_before = self._fingerprint_source(source)
        media = self.analyzer.analyze(
            source,
            frame_interval_seconds=frame_interval_seconds,
            max_frames=max_frames,
        )
        if not isinstance(media, dict):
            raise ValueError("SourceMediaAnalyzer returned malformed results.")
        if media.get("status") != "completed":
            raise RuntimeError(
                "SourceMediaAnalyzer did not complete source inspection."
            )
        source_info = media.get("source")
        audio_info = media.get("audio")
        visual_info = media.get("visual")
        if not all(isinstance(item, dict) for item in (source_info, audio_info, visual_info)):
            raise ValueError("SourceMediaAnalyzer returned incomplete source evidence.")
        duration = source_info.get("duration_seconds")
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise ValueError("Cannot determine a valid video duration.")
        frame_paths = visual_info.get("frame_paths", [])
        if not isinstance(frame_paths, list):
            raise ValueError("SourceMediaAnalyzer returned invalid frame evidence.")
        identity_after = self._fingerprint_source(source)
        if identity_before != identity_after:
            raise RuntimeError("Source video changed during media analysis.")
        evidence = {
            "duration_seconds": duration,
            "file_path": identity_after["path"],
            "file_size_bytes": identity_after["size_bytes"],
            "video": source_info.get("video"),
            "audio": {
                "available": audio_info.get("available") is True,
                "sample_rate": audio_info.get("sample_rate"),
                "channels": audio_info.get("channels"),
            },
            "visual": {
                "frame_count": len(frame_paths),
                "frame_paths": [str(path) for path in frame_paths],
                "interpretation_status": "frames_extracted_not_interpreted",
            },
        }
        base_result = {
            "source_analysis": evidence,
            "source_identity": identity_after,
            "recommendations": [],
            "review_item_count": 0,
            "review_items": [],
            "transcription": None,
            "reason": None,
        }
        if audio_info.get("available") is not True:
            identity_after = self._fingerprint_source(source)
            if identity_before != identity_after:
                raise RuntimeError("Source video changed during media analysis.")
            return {
                **base_result,
                "status": "needs_review",
                "reason": "Source video has no audio track.",
            }
        audio_path = audio_info.get("path")
        if not isinstance(audio_path, str) or not audio_path.strip():
            raise ValueError("SourceMediaAnalyzer did not provide extracted audio.")
        if self.transcriber is None:
            self.transcriber = WhisperTranscriber()
        transcription = self.transcriber.transcribe(audio_path)
        identity_after_transcription = self._fingerprint_source(source)
        if identity_before != identity_after_transcription:
            raise RuntimeError("Source video changed during media analysis.")
        segments = self._normalize_segments(transcription)
        base_result["transcription"] = {
            "language": transcription.get("language"),
            "model": transcription.get("model"),
            "text": transcription.get("text", ""),
            "segments": segments,
        }
        if not segments:
            return {
                **base_result,
                "status": "needs_review",
                "reason": "No usable speech segments were detected.",
            }
        groups = self._group_segments(
            segments,
            max_duration_seconds,
            max_gap_seconds,
        )
        recommendations = []
        review_items = []
        for group in groups:
            start = min(item["start_seconds"] for item in group)
            end = max(item["end_seconds"] for item in group)
            clip_duration = end - start
            text = " ".join(item["text"] for item in group).strip()
            if clip_duration > max_duration_seconds:
                review_items.append({
                    "start_seconds": round(start, 3),
                    "end_seconds": round(end, 3),
                    "duration_seconds": round(clip_duration, 3),
                    "transcript": text,
                    "reason": (
                        "Speech group exceeds the maximum clip duration. "
                        "Manual review is required to find natural editing boundaries."
                    ),
                    "review_status": "needs_review",
                })
                continue
            if clip_duration < min_duration_seconds:
                continue
            score, reasons = self._score_candidate(text, clip_duration)
            recommendations.append({
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "duration_seconds": round(clip_duration, 3),
                "transcript": text,
                "score": score,
                "reasons": reasons,
                "visual_evidence": self._frames_for_candidate(
                    frame_paths, duration, start, end
                ),
                "visual_analysis_status": "frames_extracted_not_interpreted",
            })
        recommendations.sort(
            key=lambda item: (item["score"], item["duration_seconds"]),
            reverse=True,
        )
        recommendations = recommendations[:max_clips]
        self._validate_recommendations(
            recommendations,
            min_duration_seconds=min_duration_seconds,
            max_duration_seconds=max_duration_seconds,
            max_clips=max_clips,
            source_duration_seconds=duration,
        )
        status = "completed" if recommendations and not review_items else "needs_review"
        reason = (
            "Some speech sections require manual review."
            if review_items
            else None
            if recommendations
            else "No speech sections met the requested duration limits."
        )
        return {
            **base_result,
            "status": status,
            "reason": reason,
            "transcription": base_result["transcription"],
            "recommendations": recommendations,
            "review_item_count": len(review_items),
            "review_items": review_items,
        }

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
    # =================================================

