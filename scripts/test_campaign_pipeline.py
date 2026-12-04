import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.orchestration.campaign_pipeline import CampaignPipelineRunner


def main():

    print("\n=== FULL CAMPAIGN PIPELINE TEST ===\n")

    source_video = Path(
        "media/input/test_source.mp4"
    ).resolve()

    if not source_video.is_file():
        raise FileNotFoundError("Synthetic test video is missing.")

    source_json = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with source_json.open(
        "r",
        encoding="utf-8-sig"
    ) as file:

        campaigns = json.load(file)

    # Configure lightweight specifications for testing.

    details = campaigns[0]["details"]

    details["requirements"]["output"].update({

        "min_duration_seconds": 4,
        "max_duration_seconds": 4,
        "resolution": "360x640",
        "max_clips_per_source": 1

    })

    details["requirements"]["editing"].update({

        "required_text": ["FOLLOW FOR MORE"],

        "captions_required": False,

        "hook_required": False,

        "cta_required": False,

        "prohibited_content": [],

        "music_policy": "",

        "required_effects": []

    })

    details["requirements"]["publishing"].update({

        "caption_required": True,

        "hashtags_required": True

    })

    with TemporaryDirectory(
        prefix="full_pipeline_",
        dir="data/database"
    ) as temp_dir:

        temp_path = Path(temp_dir)

        database = temp_path / "test.sqlite3"

        campaign_file = temp_path / "campaigns.json"

        with campaign_file.open(
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                campaigns,
                file,
                ensure_ascii=False,
                indent=4
            )

        # =====================================
        # INITIALIZE ALL SIX AGENTS
        # =====================================

        print("\nSTEP 1: INITIALIZING SYSTEM")

        runner = CampaignPipelineRunner(database)

        assert len(runner.coordinator.orchestrator.list_agents()) == 6

        print("PASS: Six agents registered.")

        # =====================================
        # AGENT 1 — CAMPAIGN DISCOVERY
        # =====================================

        print("\nSTEP 2: CAMPAIGN DISCOVERY")

        discovery = runner.discover_campaigns(campaign_file)

        assert discovery["added_to_queue"] == 2

        assert discovery["rejected"] == 1

        print("PASS: Two suitable campaigns discovered.")

        # =====================================
        # ACTIVATE FIRST CAMPAIGN
        # =====================================

        print("\nSTEP 3: CAMPAIGN ACTIVATION")

        campaign = runner.activate_next_campaign()

        assert campaign["campaign_key"] == "SIM-001"

        campaign_id = campaign["campaign_id"]

        print("PASS: First campaign activated.")

        # =====================================
        # AGENTS 2, 3 AND 4
        # =====================================

        print("\nSTEP 4: AUTOMATED PRODUCTION")

        production = runner.process_active_campaign(

            source_path=source_video,

            segments=[
                {
                    "start_seconds": 1,
                    "duration_seconds": 4
                }
            ],

            source_authorized=True

        )

        assert production["status"] == "awaiting_approval"

        approval_id = production["approval_id"]

        print("PASS: Analysis completed.")

        print("PASS: Video production completed.")

        print("PASS: Quality inspection completed.")

        print("PASS: Human approval requested.")

        # =====================================
        # VERIFY CAMPAIGN LOCK
        # =====================================

        print("\nSTEP 5: QUEUE PROTECTION")

        active = runner.coordinator.get_active_campaign()

        assert active["campaign_id"] == campaign_id

        assert active["status"] == "paused"

        waiting = [
            item
            for item in runner.coordinator.get_campaign_queue()
            if item["status"] == "queued"
        ]

        assert len(waiting) == 1

        assert waiting[0]["campaign_key"] == "SIM-002"

        print("PASS: First campaign retains execution lock.")

        print("PASS: Second campaign remains waiting.")

        # =====================================
        # HUMAN APPROVAL
        # =====================================

        print("\nSTEP 6: HUMAN APPROVAL")

        runner.approvals.approve(

            approval_id=approval_id,

            reviewer="integration_test",

            notes="Simulated human approval."

        )

        print("PASS: Human approval recorded.")

        # =====================================
        # AGENT 5 — PUBLISHING PREPARATION
        # =====================================

        print("\nSTEP 7: PUBLISHING PREPARATION")

        platforms = [
            "TikTok",
            "Instagram Reels",
            "YouTube Shorts"
        ]

        captions = {
            platform: "Discover something interesting!"
            for platform in platforms
        }

        hashtags = {
            platform: ["#technology", "#shorts"]
            for platform in platforms
        }

        publishing = runner.prepare_after_approval(

            campaign_id=campaign_id,

            approval_id=approval_id,

            captions=captions,

            hashtags=hashtags

        )

        assert publishing["status"] == "packages_ready"

        assert publishing["packages_created"] == 3

        print("PASS: Three publishing packages prepared.")

        # =====================================
        # VERIFY AGENT 6 — SYSTEM MONITORING
        # =====================================

        print("\nSTEP 8: SYSTEM MONITORING")

        monitoring = runner.monitor_system()

        assert monitoring["status"] == "completed"

        system_report = monitoring["result"]["report"]

        assert system_report["active_campaign"]["campaign_id"] == campaign_id

        assert system_report["agent_count"] == 6

        print("PASS: Agent 6 monitored the system.")

        # =====================================
        # PUBLICATION TRACKING
        # =====================================

        print("\nSTEP 9: SIMULATED PUBLICATION TRACKING")

        packages = runner.publishing.list_packages(campaign_id)

        assert len(packages) == 3

        completion = None

        for index, package in enumerate(packages, start=1):

            completion = runner.record_publication(

                campaign_id=campaign_id,

                package_id=package["package_id"],

                publication_url=(
                    f"https://example.invalid/test-publication-{index}"
                )

            )

            print(f"Publication record {index}/3 saved.")

        assert completion["status"] == "completed"

        print("PASS: All publication records completed.")

        # =====================================
        # VERIFY SEQUENTIAL PROGRESSION
        # =====================================

        print("\nSTEP 10: NEXT CAMPAIGN ACTIVATION")

        next_campaign = runner.coordinator.get_active_campaign()

        assert next_campaign["campaign_key"] == "SIM-002"

        assert next_campaign["status"] == "active"

        first_workflow = runner.workflow.get_workflow(
            campaign_id
        )

        second_workflow = runner.workflow.get_workflow(
            next_campaign["campaign_id"]
        )

        assert first_workflow["stage"] == "completed"

        assert second_workflow["stage"] == "analysis"

        print("PASS: First campaign completed.")

        print("PASS: Second campaign automatically activated.")

        # =====================================
        # FINAL RESULTS
        # =====================================

        print("\n=== FINAL RESULTS ===")

        print("Agents registered: 6")

        print("Campaigns discovered: 2")

        print("First campaign: COMPLETED")

        print("Production workflow: PASSED")

        print("Human approval: PASSED")

        print("Publishing packages: 3")

        print("Publication tracking: PASSED")

        print("System monitoring: PASSED")

        print("Second campaign: AUTOMATICALLY ACTIVATED")

        print("\nALL FULL PIPELINE TESTS PASSED.")


if __name__ == "__main__":
    main()