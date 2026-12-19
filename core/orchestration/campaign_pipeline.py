from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.orchestration.workflow_manager import WorkflowManager
from core.database.connection import DatabaseConnections

from core.production_coordinates_store import ProductionCoordinatesStore

from core.publishing.approval_manager import ApprovalManager
from core.publishing.publishing_manager import PublishingManager

from agents.campaign_analyst.agent import CampaignAnalyst
from agents.video_producer.agent import VideoProducer
from agents.clipping_editor.agent import VideoEditorAgent
from agents.quality_inspector.agent import QualityInspector
from agents.distribution_performance.agent import SocialPublisher
from agents.system_manager.agent import SystemManager


class CampaignPipelineRunner:

    def __init__(self, database_connections: DatabaseConnections):

        # Shared infrastructure.

        self.coordinator = CampaignCoordinator(database_connections)

        self.workflow = WorkflowManager(
            self.coordinator.database_connections
        )

        self.coordinates = ProductionCoordinatesStore(
            self.coordinator.database_connections
        )

        self.approvals = ApprovalManager(
            self.coordinator.database_connections
        )

        self.publishing = PublishingManager(
            self.coordinator.database_connections
        )

        # Six specialized agents.

        
        self.analyst = CampaignAnalyst(self.coordinator)

        self.producer = VideoProducer(self.coordinator)
        self.editor = VideoEditorAgent(self.coordinator)

        self.quality = QualityInspector(self.coordinator)

        self.publisher = SocialPublisher(self.coordinator)

        self.system_manager = SystemManager(self.coordinator)

        self._register_agents()

    def _register_agents(self):

        agents = [

            self.analyst,
            self.producer,
            self.editor,
            self.quality,
            self.publisher,
            self.system_manager

        ]

        for agent in agents:
            agent.register()

        print("\n[PIPELINE] Six agents registered.")

    # -------------------------------------------------
    # CAMPAIGN DISCOVERY
    # -------------------------------------------------

    def discover_campaigns(self, source_file):

        task_id = self.analyst.submit_discovery_task(
                      source_file
                    )

        result = self.coordinator.orchestrator.run_task(
            task_id
        )

        if result["status"] != "completed":

            raise RuntimeError(
                "Campaign discovery failed."
            )

        # Register discovered campaigns in workflow storage.

        for campaign in self.coordinator.get_campaign_queue():

            if campaign["status"] != "queued":
                continue

            existing = self.workflow.get_workflow(
                campaign["campaign_id"]
            )

            if existing is None:

                self.workflow.register_campaign(
                    campaign["campaign_id"]
                )

        print("[PIPELINE] Campaign discovery completed.")

        return result["result"]

    # -------------------------------------------------
    # ACTIVATE NEXT CAMPAIGN
    # -------------------------------------------------

    def activate_next_campaign(self):

        campaign = self.coordinator.start_next_campaign()

        if campaign is None:
            return None

        campaign_id = campaign["campaign_id"]

        existing = self.workflow.get_workflow(
            campaign_id
        )

        if existing is None:

            self.workflow.register_campaign(
                campaign_id
            )

        state = self.workflow.get_workflow(
            campaign_id
        )

        if state["stage"] != "queued":

            raise RuntimeError(
                f"Unexpected campaign stage: {state['stage']}"
            )

        self.workflow.transition(

            campaign_id,

            "analysis",

            actor="pipeline_runner",

            reason="Campaign activated for processing."

        )

        print(
            f"\n[PIPELINE] Processing: {campaign['title']}"
        )

        return campaign

    # -------------------------------------------------
    # FAILURE HANDLING
    # -------------------------------------------------

    def _fail_campaign(self, campaign_id, reason):

        active = self.coordinator.get_active_campaign()

        if active and active["status"] == "active":

            self.coordinator.fail_campaign(
                campaign_id,
                reason
            )

        self.workflow.transition(

            campaign_id,

            "failed",

            actor="pipeline_runner",

            reason=reason

        )

        print(
            f"[PIPELINE] Campaign failed: {reason}"
        )

        return {
            "status": "failed",
            "campaign_id": campaign_id,
            "reason": reason
        }

    # -------------------------------------------------
    # AGENT EXECUTION
    # -------------------------------------------------

    def _run_agent_task(self, campaign_id, task_id):

        result = self.coordinator.run_agent_task(
            campaign_id,
            task_id
        )

        return result

    # -------------------------------------------------
    # COMPLETE PRODUCTION THROUGH AGENT 4
    # -------------------------------------------------

    def process_active_campaign(
        self,
        source_path,
        source_authorized=False
    ):

        if source_authorized is not True:
            raise PermissionError(
                "Source authorization is required before processing."
            )

        campaign = self.coordinator.get_active_campaign()

        if campaign is None:
            raise RuntimeError("There is no active campaign.")

        campaign_id = campaign["campaign_id"]

        if campaign["status"] != "active":
            raise RuntimeError(
                "Active campaign is paused or failed."
            )

        state = self.workflow.get_workflow(campaign_id)

        if state is None or state["stage"] != "analysis":
            raise RuntimeError(
                "Campaign is not ready for analysis."
            )

        # AGENT 2: CAMPAIGN ANALYST
        # Evaluates campaign requirements and saves initial coordinates.

        print("\\n[PIPELINE] AGENT 2: Campaign requirements analysis")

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

        print("\\n[PIPELINE] AGENT 3: Source-media analysis")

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
            self.coordinator.pause_campaign(campaign_id)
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

        print("\\n[PIPELINE] AGENT 4: Video editing")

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

        # AGENT 4: QUALITY INSPECTOR

        print("\n[PIPELINE] AGENT 4: Quality inspection")

        task_id = self.quality.submit_quality_task(
            campaign_id,
            production_report["clips"]
        )

        quality = self._run_agent_task(
            campaign_id,
            task_id
        )

        if not isinstance(quality, dict) or quality.get("status") != "completed":

            return self._fail_campaign(
                campaign_id,
                quality.get(
                    "error",
                    "Quality inspection failed."
                ) if isinstance(quality, dict) else "Quality inspection failed."
            )

        quality_report = quality.get("result")

        required_quality_fields = {
            "campaign_id",
            "coordinates_version",
            "status",
            "clips_inspected",
            "clips_passed",
            "clips_failed",
            "clip_reports",
            "final_clips",
            "manual_review_required",
            "publishing_authorized",
        }
        if not isinstance(quality_report, dict) or not required_quality_fields.issubset(
            quality_report
        ):
            return self._fail_campaign(
                campaign_id,
                "Quality inspection returned a malformed report or omitted required fields."
            )

        inspected = quality_report.get("clips_inspected")
        passed = quality_report.get("clips_passed")
        failed = quality_report.get("clips_failed")
        clip_reports = quality_report.get("clip_reports")
        final_clips = quality_report.get("final_clips")
        manual_review = quality_report.get("manual_review_required")
        quality_status = quality_report.get("status")
        valid_counts = all(
            isinstance(count, int) and not isinstance(count, bool) and count >= 0
            for count in (inspected, passed, failed)
        )
        required_technical_checks = {
            "duration",
            "resolution",
            "aspect_ratio",
        }
        valid_clip_reports = (
            isinstance(clip_reports, list)
            and valid_counts
            and len(clip_reports) == inspected
            and all(
                isinstance(item, dict)
                and isinstance(item.get("clip_number"), int)
                and not isinstance(item.get("clip_number"), bool)
                and item.get("clip_number") >= 1
                and item.get("status") in (
                    "technical_passed",
                    "technical_failed",
                    "final_technical_failed",
                    "finishing_failed",
                )
                and isinstance(item.get("checks"), dict)
                and (
                    item.get("status") != "technical_passed"
                    or all(
                        isinstance(item["checks"].get(stage), dict)
                        and bool(item["checks"][stage])
                        and required_technical_checks.issubset(
                            item["checks"][stage]
                        )
                        and all(
                            isinstance(check, dict)
                            and check.get("passed") is True
                            for check in item["checks"][stage].values()
                        )
                        for stage in ("initial", "final")
                    )
                )
                and all(
                    isinstance(checks, dict)
                    and all(
                        isinstance(check, dict)
                        and isinstance(check.get("passed"), bool)
                        for check in checks.values()
                    )
                    for checks in item["checks"].values()
                )
                and isinstance(item.get("finishing"), dict)
                for item in clip_reports
            )
        )
        valid_final_clips = (
            isinstance(final_clips, list)
            and all(
                isinstance(item, dict)
                and isinstance(item.get("clip_number"), int)
                and not isinstance(item.get("clip_number"), bool)
                and item.get("clip_number") >= 1
                and isinstance(item.get("output_path"), str)
                and bool(item.get("output_path"))
                for item in final_clips
            )
        )
        status_matches_counts = (
            quality_status == "needs_human_review"
            and valid_counts
            and inspected > 0
            and passed == inspected
            and failed == 0
            and valid_clip_reports
            and all(item["status"] == "technical_passed" for item in clip_reports)
            and valid_final_clips
            and len(final_clips) == passed
        ) or (
            quality_status == "technical_failed"
            and valid_counts
            and inspected > 0
            and passed + failed == inspected
            and failed > 0
            and valid_clip_reports
            and valid_final_clips
            and len(final_clips) == passed
        )

        if (
            quality_report.get("campaign_id") != campaign_id
            or quality_report.get("coordinates_version")
            != approved_coordinates_version
            or not status_matches_counts
            or not isinstance(manual_review, list)
            or not all(isinstance(item, str) for item in manual_review)
            or quality_report.get("publishing_authorized") is not False
        ):
            return self._fail_campaign(
                campaign_id,
                "Quality inspection returned an invalid result, mismatched campaign, or Production Coordinates version."
            )

        if quality_report.get("status") != "needs_human_review":

            return self._fail_campaign(
                campaign_id,
                "One or more clips failed technical inspection."
            )

        approval_id = self.approvals.request_review(
            campaign_id=campaign_id,
            coordinates_version=quality_report["coordinates_version"],
            quality_report=quality_report
        )

        self.coordinator.pause_campaign(campaign_id)

        self.workflow.transition(
            campaign_id,
            "awaiting_approval",
            actor="quality_inspector",
            reason="Videos finished and awaiting human approval."
        )

        print("\n[PIPELINE] Production completed.")
        print("[PIPELINE] Human approval required.")

        return {
            "status": "awaiting_approval",
            "campaign_id": campaign_id,
            "approval_id": approval_id,
            "analysis_report": analysis_report,
            "quality_report": quality_report
        }

    # -------------------------------------------------
    # PREPARE AFTER HUMAN APPROVAL
    # -------------------------------------------------

    def prepare_after_approval(
        self,
        campaign_id,
        approval_id,
        captions=None,
        hashtags=None
    ):

        approval = self.approvals.get_review(
            approval_id
        )

        if approval["campaign_id"] != campaign_id:

            raise RuntimeError(
                "Approval belongs to another campaign."
            )

        if approval["status"] == "pending":

            return {
                "status": "awaiting_approval"
            }

        if approval["status"] == "rejected":

            return {
                "status": "rejected",
                "message": (
                    "Campaign remains paused pending revision."
                )
            }

        if approval["status"] != "approved":

            raise RuntimeError(
                "Only approved campaigns can proceed to publishing."
            )

        state = self.workflow.get_workflow(
            campaign_id
        )

        if state["stage"] == "awaiting_approval":

            self.coordinator.resume_campaign(
                campaign_id
            )

            self.workflow.transition(

                campaign_id,

                "publishing_preparation",

                actor="human_approval",

                reason="Video approved for publishing preparation."

            )

        elif state["stage"] != "publishing_preparation":

            raise RuntimeError(
                "Campaign is not ready for publishing preparation."
            )

        # AGENT 5: SOCIAL PUBLISHER

        task_id = self.publisher.submit_preparation_task(

            campaign_id=campaign_id,

            approval_id=approval_id,

            captions=captions,

            hashtags=hashtags

        )

        result = self.coordinator.run_agent_task(
            campaign_id,
            task_id
        )

        if result["status"] != "completed":

            return self._fail_campaign(
                campaign_id,
                result.get(
                    "error",
                    "Publishing preparation failed."
                )
            )

        report = result["result"]

        if report["status"] == "metadata_required":

            return report

        self.workflow.transition(

            campaign_id,

            "awaiting_publication",

            actor="social_publisher",

            reason="Publishing packages prepared."

        )

        print(
            "[PIPELINE] Publishing packages are ready."
        )

        return report

    # -------------------------------------------------
    # PUBLICATION TRACKING
    # -------------------------------------------------

    def record_publication(
        self,
        campaign_id,
        package_id,
        publication_url
    ):

        active = self.coordinator.get_active_campaign()

        if (
            active is None
            or active["campaign_id"] != campaign_id
        ):

            raise RuntimeError(
                "Campaign is not authorized for publication tracking."
            )

        state = self.workflow.get_workflow(
            campaign_id
        )

        if state["stage"] != "awaiting_publication":

            raise RuntimeError(
                "Campaign is not awaiting publication."
            )

        self.publishing.record_publication(
            package_id,
            publication_url
        )

        packages = self.publishing.list_packages(
            campaign_id
        )

        all_published = (

            bool(packages)

            and all(
                package["status"] == "published"
                for package in packages
            )

        )

        if not all_published:

            return {
                "status": "publication_in_progress",
                "remaining": sum(
                    package["status"] != "published"
                    for package in packages
                )
            }

        # Complete workflow.

        self.workflow.transition(

            campaign_id,

            "completed",

            actor="publication_tracker",

            reason="All publication packages recorded."

        )

        self.coordinator.complete_campaign(
            campaign_id
        )

        print("\n[PIPELINE] Campaign completed.")

        # Activate the next waiting campaign.

        next_campaign = self.activate_next_campaign()

        return {

            "status": "completed",

            "campaign_id": campaign_id,

            "next_campaign": next_campaign

        }

    # -------------------------------------------------
    # AGENT 6: SYSTEM MONITORING
    # -------------------------------------------------

    def monitor_system(self):

        task_id = self.system_manager.submit_monitoring_task()

        return self.coordinator.orchestrator.run_task(
            task_id
        )


