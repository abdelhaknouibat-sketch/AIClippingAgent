from pathlib import Path

path = Path("core/orchestration/campaign_pipeline.py")
text = path.read_text(encoding="utf-8")

start_marker = "        # AGENT 2: CAMPAIGN ANALYST"
end_marker = "        # AGENT 4: QUALITY INSPECTOR"

start = text.find(start_marker)
end = text.find(end_marker, start)

if start < 0 or end < 0:
    raise SystemExit("Could not find exact pipeline section markers.")

replacement = '''        # AGENT 2: CAMPAIGN ANALYST
        # Evaluates campaign requirements and saves initial coordinates.

        print("\\\\n[PIPELINE] AGENT 2: Campaign requirements analysis")

        task_id = self.analyst.submit_analysis_task(campaign_id)
        analysis = self._run_agent_task(campaign_id, task_id)

        if not isinstance(analysis, dict) or analysis.get("status") != "completed":
            return self._fail_campaign(
                campaign_id,
                analysis.get("error", "Campaign requirements analysis failed.")
                if isinstance(analysis, dict)
                else "Campaign requirements analysis failed."
            )

        analysis_report = analysis.get("result")

        required_fields = {
            "campaign_id",
            "coordinates_version",
            "status",
            "unknown_requirements",
            "blocking_issues",
            "requirements_status",
            "media_analysis_status",
            "media_analysis_reason",
            "recommendation_count",
        }

        if not isinstance(analysis_report, dict) or not required_fields.issubset(analysis_report):
            return self._fail_campaign(
                campaign_id,
                "Campaign Analyst returned a malformed requirements report."
            )

        initial_version = analysis_report.get("coordinates_version")

        if (
            analysis_report.get("campaign_id") != campaign_id
            or not isinstance(initial_version, int)
            or isinstance(initial_version, bool)
            or initial_version < 1
            or analysis_report.get("status") != "needs_review"
            or analysis_report.get("requirements_status") not in (
                "needs_review",
                "ready_for_production",
            )
            or analysis_report.get("media_analysis_status") != "not_run"
            or analysis_report.get("media_analysis_reason") is not None
            or analysis_report.get("recommendation_count") != 0
            or not isinstance(analysis_report.get("unknown_requirements"), list)
            or not all(isinstance(item, str) for item in analysis_report["unknown_requirements"])
            or not isinstance(analysis_report.get("blocking_issues"), list)
            or not all(isinstance(item, str) for item in analysis_report["blocking_issues"])
        ):
            return self._fail_campaign(
                campaign_id,
                "Campaign Analyst report contains invalid requirements-analysis values."
            )

        if analysis_report["requirements_status"] != "ready_for_production":
            self.workflow.transition(
                campaign_id,
                "needs_review",
                actor="campaign_analyst",
                reason="Campaign requirements require human review."
            )
            return {
                "status": "needs_review",
                "campaign_id": campaign_id,
                "analysis_report": analysis_report,
            }

        try:
            saved_coordinates = self.coordinates.get_current(campaign_id)
        except (TypeError, ValueError) as error:
            return self._fail_campaign(
                campaign_id,
                f"Initial Production Coordinates are invalid: {error}"
            )

        if (
            saved_coordinates is None
            or saved_coordinates.get("campaign_id") != campaign_id
            or saved_coordinates.get("version_verified") is not True
            or saved_coordinates.get("version") != initial_version
            or saved_coordinates["coordinates"].get("coordinates_version") != initial_version
            or saved_coordinates["coordinates"].get("campaign", {}).get("campaign_id") != campaign_id
        ):
            return self._fail_campaign(
                campaign_id,
                "Campaign Analyst did not save the expected initial Production Coordinates."
            )

        # AGENT 3: VIDEOPRODUCER
        # Analyzes authorized source media and updates Production Coordinates.

        print("\\\\n[PIPELINE] AGENT 3: Source-media analysis")

        task_id = self.producer.submit_media_analysis_task(
            campaign_id=campaign_id,
            source_path=source_path,
            source_authorized=source_authorized,
            expected_coordinates_version=initial_version,
        )

        media_result = self._run_agent_task(campaign_id, task_id)

        if not isinstance(media_result, dict) or media_result.get("status") != "completed":
            return self._fail_campaign(
                campaign_id,
                media_result.get("error", "Source-media analysis failed.")
                if isinstance(media_result, dict)
                else "Source-media analysis failed."
            )

        media_report = media_result.get("result")

        if (
            not isinstance(media_report, dict)
            or media_report.get("campaign_id") != campaign_id
            or not isinstance(media_report.get("coordinates_version"), int)
            or isinstance(media_report.get("coordinates_version"), bool)
            or media_report.get("coordinates_version") <= initial_version
            or media_report.get("status") not in ("ready_for_production", "needs_review")
            or media_report.get("media_analysis_status") not in ("completed", "needs_review")
            or not isinstance(media_report.get("recommendation_count"), int)
            or isinstance(media_report.get("recommendation_count"), bool)
            or media_report.get("recommendation_count") < 0
            or (
                media_report.get("media_analysis_reason") is not None
                and not isinstance(media_report.get("media_analysis_reason"), str)
            )
        ):
            return self._fail_campaign(
                campaign_id,
                "VideoProducer returned an invalid media-analysis report."
            )

        if media_report["status"] == "needs_review":
            self.workflow.transition(
                campaign_id,
                "needs_review",
                actor="video_producer",
                reason="Source-media analysis requires human review."
            )
            return {
                "status": "needs_review",
                "campaign_id": campaign_id,
                "analysis_report": analysis_report,
                "media_analysis_report": media_report,
            }

        if (
            media_report["media_analysis_status"] != "completed"
            or media_report["recommendation_count"] < 1
        ):
            return self._fail_campaign(
                campaign_id,
                "Source-media analysis is incomplete or produced no clip recommendations."
            )

        try:
            saved_coordinates = self.coordinates.get_current(campaign_id)
        except (TypeError, ValueError) as error:
            return self._fail_campaign(
                campaign_id,
                f"Media-analysis Production Coordinates are invalid: {error}"
            )

        approved_coordinates_version = media_report["coordinates_version"]

        if (
            saved_coordinates is None
            or saved_coordinates.get("campaign_id") != campaign_id
            or saved_coordinates.get("version_verified") is not True
            or saved_coordinates.get("version") != approved_coordinates_version
            or saved_coordinates["coordinates"].get("coordinates_version") != approved_coordinates_version
            or saved_coordinates["coordinates"].get("campaign", {}).get("campaign_id") != campaign_id
        ):
            return self._fail_campaign(
                campaign_id,
                "VideoProducer did not save the reported Production Coordinates version."
            )

        saved_analysis = saved_coordinates["coordinates"]["analysis"]

        if (
            saved_analysis.get("status") != "ready_for_production"
            or saved_analysis.get("requirements_status") != "ready_for_production"
            or saved_analysis.get("media_analysis_status") != "completed"
            or saved_analysis.get("recommendation_count") != media_report["recommendation_count"]
        ):
            return self._fail_campaign(
                campaign_id,
                "Saved Production Coordinates do not match the completed media-analysis report."
            )

        try:
            source_analysis = saved_analysis.get("source_analysis")
            source_duration = (
                source_analysis.get("duration_seconds")
                if isinstance(source_analysis, dict)
                else None
            )
            self.producer._validate_recommendations(
                saved_analysis.get("recommendations"),
                min_duration_seconds=saved_coordinates["coordinates"]["output"]["min_duration_seconds"],
                max_duration_seconds=saved_coordinates["coordinates"]["output"]["max_duration_seconds"],
                max_clips=saved_coordinates["coordinates"]["output"]["max_clips_per_source"],
                source_duration_seconds=source_duration,
            )
        except (KeyError, TypeError, ValueError) as error:
            return self._fail_campaign(
                campaign_id,
                f"Saved clip recommendations failed validation: {error}"
            )

        if not saved_analysis["recommendations"]:
            return self._fail_campaign(
                campaign_id,
                "Source-media analysis produced no clip recommendations."
            )

        # AGENT 4: VIDEO EDITOR
        # Produces clips using the validated saved Production Coordinates.

        self.workflow.transition(
            campaign_id,
            "production",
            actor="video_producer",
            reason="Requirements and source-media analysis completed; Production Coordinates saved."
        )

        print("\\\\n[PIPELINE] AGENT 4: Video editing")

        task_id = self.editor.submit_production_task(
            campaign_id=campaign_id,
            source_path=source_path,
            source_authorized=source_authorized,
            expected_coordinates_version=approved_coordinates_version,
        )

        production = self._run_agent_task(campaign_id, task_id)

        if not isinstance(production, dict) or production.get("status") != "completed":
            return self._fail_campaign(
                campaign_id,
                production.get("error", "Video editing failed.")
                if isinstance(production, dict)
                else "Video editing failed."
            )

        production_report = production.get("result")

        if (
            not isinstance(production_report, dict)
            or production_report.get("campaign_id") != campaign_id
            or production_report.get("coordinates_version") != approved_coordinates_version
            or production_report.get("status") != "drafts_generated"
            or not isinstance(production_report.get("clips"), list)
            or not production_report["clips"]
        ):
            return self._fail_campaign(
                campaign_id,
                "VideoEditorAgent did not report valid drafts for the approved Production Coordinates version."
            )

        self.workflow.transition(
            campaign_id,
            "quality_check",
            actor="video_editor"
        )

'''

text = text[:start] + replacement + text[end:]
path.write_text(text, encoding="utf-8")
print("Pipeline analysis/editor split patch applied.")
