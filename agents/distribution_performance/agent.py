from core.orchestration.campaign_coordinator import CampaignCoordinator

from core.production_coordinates_store import (
    ProductionCoordinatesStore
)

from core.publishing.approval_manager import ApprovalManager

from core.publishing.publishing_manager import PublishingManager


class SocialPublisher:

    NAME = "social_publisher"

    def __init__(self, coordinator):

        self.coordinator = coordinator

        self.coordinates_store = ProductionCoordinatesStore(
            coordinator.database_connections
        )

        self.approval_manager = ApprovalManager(
            coordinator.database_connections
        )

        self.publishing_manager = PublishingManager(
            coordinator.database_connections
        )

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Prepares approved campaign videos for "
                "social media distribution and tracks publications."
            ),
            handler=self.handle_publishing_task
        )

    def submit_preparation_task(
        self,
        campaign_id,
        approval_id,
        captions=None,
        hashtags=None
    ):

        return self.coordinator.submit_agent_task(

            campaign_id=campaign_id,

            agent_name=self.NAME,

            task_type="prepare_publication",

            payload={

                "campaign_id": campaign_id,

                "approval_id": approval_id,

                "captions": captions or {},

                "hashtags": hashtags or {}

            }

        )

    def handle_publishing_task(self, payload):

        campaign_id = payload.get("campaign_id")

        system_campaign_id = payload.get(
            "_system_campaign_id"
        )

        if campaign_id != system_campaign_id:

            raise RuntimeError(
                "Campaign identity verification failed."
            )

        active = self.coordinator.get_active_campaign()

        if (
            active is None
            or active["campaign_id"] != campaign_id
            or active["status"] != "active"
        ):

            raise RuntimeError(
                "Campaign is not authorized for publishing."
            )

        approval_id = payload.get("approval_id")

        if not approval_id:

            raise ValueError(
                "Human approval reference is missing."
            )

        # Verify human approval.

        approval = self.approval_manager.get_review(
            approval_id
        )

        if approval["campaign_id"] != campaign_id:

            raise RuntimeError(
                "Approval belongs to another campaign."
            )

        if approval["status"] != "approved":

            raise PermissionError(
                "Publishing preparation requires human approval."
            )

        # Retrieve current coordinates.

        saved = self.coordinates_store.get_current(
            campaign_id
        )

        if saved is None:

            raise RuntimeError(
                "Production Coordinates not found."
            )

        if saved["version"] != approval["coordinates_version"]:

            raise RuntimeError(
                "Approval references outdated Production Coordinates."
            )

        # Verify approval report.

        quality_report = approval["quality_report"]

        if quality_report.get("clips_failed") != 0:

            raise RuntimeError(
                "Quality report contains failed videos."
            )

        # Prepare platform packages.

        packages = self.publishing_manager.prepare_packages(

            campaign_id=campaign_id,

            approval_id=approval_id,

            coordinates=saved["coordinates"],

            coordinates_version=saved["version"],

            captions=payload.get("captions", {}),

            hashtags=payload.get("hashtags", {})

        )

        ready = sum(
            package["status"] == "ready"
            for package in packages
        )

        incomplete = sum(
            package["status"] == "needs_metadata"
            for package in packages
        )

        result = {

            "campaign_id": campaign_id,

            "approval_id": approval_id,

            "status": (
                "packages_ready"
                if incomplete == 0
                else "metadata_required"
            ),

            "packages_created": len(packages),

            "packages_ready": ready,

            "packages_needing_metadata": incomplete,

            "packages": packages,

            "automatic_publishing": False

        }

        print("\n[SOCIAL PUBLISHER] Preparation completed.")

        print(f"Packages created: {len(packages)}")
        print(f"Ready: {ready}")
        print(f"Metadata required: {incomplete}")

        return result
