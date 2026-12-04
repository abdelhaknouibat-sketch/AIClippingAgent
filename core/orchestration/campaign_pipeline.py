from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.orchestration.workflow_manager import WorkflowManager

from core.production_coordinates_store import ProductionCoordinatesStore

from core.publishing.approval_manager import ApprovalManager
from core.publishing.publishing_manager import PublishingManager

from agents.campaign_hunter.agent import CampaignHunter
from agents.campaign_analyst.agent import CampaignAnalyst
from agents.clipping_editor.agent import VideoProducer
from agents.quality_inspector.agent import QualityInspector
from agents.distribution_performance.agent import SocialPublisher
from agents.system_manager.agent import SystemManager


class CampaignPipelineRunner:

    def __init__(self, db_path=None):

        # Shared infrastructure.

        self.coordinator = CampaignCoordinator(db_path)

        self.workflow = WorkflowManager(
            self.coordinator.db_path
        )

        self.coordinates = ProductionCoordinatesStore(
            self.coordinator.db_path
        )

        self.approvals = ApprovalManager(
            self.coordinator.db_path
        )

        self.publishing = PublishingManager(
            self.coordinator.db_path
        )

        # Six specialized agents.

        self.hunter = CampaignHunter(self.coordinator)

        self.analyst = CampaignAnalyst(self.coordinator)

        self.producer = VideoProducer(self.coordinator)

        self.quality = QualityInspector(self.coordinator)

        self.publisher = SocialPublisher(self.coordinator)

        self.system_manager = SystemManager(self.coordinator)

        self._register_agents()

    def _register_agents(self):

        agents = [

            self.hunter,
            self.analyst,
            self.producer,
            self.quality,
            self.publisher,
            self.system_manager

        ]

        for agent in agents:
            agent.register()

        print("\n[PIPELINE] All six agents registered.")

    # -------------------------------------------------
    # CAMPAIGN DISCOVERY
    # -------------------------------------------------

    def discover_campaigns(self, source_file):

        task_id = self.hunter.submit_discovery_task(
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
        segments,
        source_authorized=False
    ):

        campaign = self.coordinator.get_active_campaign()

        if campaign is None:

            raise RuntimeError(
                "There is no active campaign."
            )

        campaign_id = campaign["campaign_id"]

        if campaign["status"] != "active":

            raise RuntimeError(
                "Active campaign is paused or failed."
            )

        state = self.workflow.get_workflow(
            campaign_id
        )

        if state is None or state["stage"] != "analysis":

            raise RuntimeError(
                "Campaign is not ready for analysis."
            )

        # ---------------------------------------------
        # AGENT 2 — CAMPAIGN ANALYSIS
        # ---------------------------------------------

        print("\n[PIPELINE] AGENT 2: Campaign analysis")

        task_id = self.analyst.submit_analysis_task(
            campaign_id
        )

        analysis = self._run_agent_task(
            campaign_id,
            task_id
        )

        if analysis["status"] != "completed":

            return self._fail_campaign(
                campaign_id,
                analysis.get("error", "Campaign analysis failed.")
            )

        analysis_report = analysis["result"]

        if analysis_report["status"] == "needs_review":

            self.workflow.transition(

                campaign_id,

                "needs_review",

                actor="campaign_analyst",

                reason="Campaign requirements need clarification."

            )

            return {
                "status": "needs_review",
                "campaign_id": campaign_id,
                "issues": analysis_report["blocking_issues"]
            }

        self.workflow.transition(
            campaign_id,
            "production",
            actor="campaign_analyst"
        )

        # ---------------------------------------------
        # AGENT 3 — VIDEO PRODUCTION
        # ---------------------------------------------

        print("\n[PIPELINE] AGENT 3: Video production")

        task_id = self.producer.submit_production_task(

            campaign_id=campaign_id,

            source_path=source_path,

            segments=segments,

            source_authorized=source_authorized

        )

        production = self._run_agent_task(
            campaign_id,
            task_id
        )

        if production["status"] != "completed":

            return self._fail_campaign(
                campaign_id,
                production.get("error", "Video production failed.")
            )

        production_report = production["result"]

        self.workflow.transition(
            campaign_id,
            "quality_check",
            actor="video_producer"
        )

        # ---------------------------------------------
        # AGENT 4 — QUALITY INSPECTION AND FINISHING
        # ---------------------------------------------

        print("\n[PIPELINE] AGENT 4: Quality inspection")

        task_id = self.quality.submit_quality_task(

            campaign_id,

            production_report["clips"]

        )

        quality = self._run_agent_task(
            campaign_id,
            task_id
        )

        if quality["status"] != "completed":

            return self._fail_campaign(
                campaign_id,
                quality.get("error", "Quality inspection failed.")
            )

        quality_report = quality["result"]

        if quality_report["status"] != "needs_human_review":

            return self._fail_campaign(
                campaign_id,
                "One or more clips failed technical inspection."
            )

        # Create approval request before pausing.

        approval_id = self.approvals.request_review(

            campaign_id=campaign_id,

            coordinates_version=quality_report[
                "coordinates_version"
            ],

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

            "quality_report": quality_report

        }

    # -------------------------------------------------
    # AGENT 5 — PREPARE APPROVED VIDEOS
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

        # Run Agent 5.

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
                result.get("error", "Publishing preparation failed.")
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
    # AGENT 6 — SYSTEM MONITORING
    # -------------------------------------------------

    def monitor_system(self):

        task_id = self.system_manager.submit_monitoring_task()

        return self.coordinator.orchestrator.run_task(
            task_id
        )