import unittest

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_pipeline import CampaignPipelineRunner


EXPECTED_AGENTS = {
    "campaign_hunter",
    "campaign_analyst",
    "video_editor",
    "quality_inspector",
    "social_publisher",
    "system_manager",
}


class CampaignPipelineArchitectureTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = TemporaryDirectory(prefix="pipeline_architecture_")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        database = self.root / "pipeline.sqlite3"
        create_new_database(database)
        self.runner = CampaignPipelineRunner(DatabaseConnections(database))

    def test_exact_six_roles_and_campaign_hunter_discovery(self):
        agents = self.runner.coordinator.orchestrator.list_agents()
        self.assertEqual({agent["name"] for agent in agents}, EXPECTED_AGENTS)
        self.assertEqual(len(agents), 6)

        report = self.runner.discover_campaigns(
            Path("sample_data/simulated_campaigns/campaigns.json")
        )
        self.assertEqual(report["added_to_queue"], 2)

        tasks = self.runner.coordinator.orchestrator.list_tasks()
        self.assertEqual(tasks[-1]["agent_name"], "campaign_hunter")

    def test_incomplete_source_analysis_never_submits_editor_task(self):
        self.runner.discover_campaigns(
            Path("sample_data/simulated_campaigns/campaigns.json")
        )
        campaign = self.runner.activate_next_campaign()

        result = self.runner.process_active_campaign(
            source_path=self.root / "missing_source.mp4",
            source_authorized=True,
        )

        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(
            result["analysis_report"]["media_analysis_status"],
            "needs_review",
        )
        tasks = self.runner.coordinator.orchestrator.list_tasks()
        campaign_tasks = [
            task for task in tasks
            if campaign["campaign_id"] in task.get("payload_json", "")
        ]
        self.assertFalse(any(
            task["agent_name"] == "video_editor"
            for task in campaign_tasks
        ))
        self.assertEqual(
            self.runner.workflow.get_workflow(campaign["campaign_id"])["stage"],
            "needs_review",
        )

    def test_social_publisher_rejects_pending_human_approval(self):
        self.runner.discover_campaigns(
            Path("sample_data/simulated_campaigns/campaigns.json")
        )
        campaign = self.runner.activate_next_campaign()
        pending_clip = self.root / "pending_approval.mp4"
        pending_clip.write_bytes(b"test clip bytes")
        quality_report = {
            "campaign_id": campaign["campaign_id"],
            "coordinates_version": 1,
            "status": "needs_human_review",
            "clips_inspected": 1,
            "clips_passed": 1,
            "clips_failed": 0,
            "final_clips": [{
                "clip_number": 1,
                "output_path": str(pending_clip),
            }],
            "publishing_authorized": False,
        }
        approval_id = self.runner.approvals.request_review(
            campaign_id=campaign["campaign_id"],
            coordinates_version=1,
            quality_report=quality_report,
        )
        task_id = self.runner.publisher.submit_preparation_task(
            campaign_id=campaign["campaign_id"],
            approval_id=approval_id,
        )

        result = self.runner.coordinator.run_agent_task(
            campaign["campaign_id"],
            task_id,
        )

        self.assertEqual(result["status"], "failed")
        self.assertIn("human approval", result["error"].lower())
        self.assertEqual(
            self.runner.approvals.get_review(approval_id)["status"],
            "pending",
        )

    def test_duplicate_pipeline_stage_claim_is_rejected(self):
        self.runner.discover_campaigns(
            Path("sample_data/simulated_campaigns/campaigns.json")
        )
        campaign = self.runner.activate_next_campaign()
        campaign_id = campaign["campaign_id"]

        self.runner.workflow.transition(
            campaign_id,
            "analysis_running",
            actor="pipeline_runner",
        )
        with self.assertRaisesRegex(RuntimeError, "Invalid workflow transition"):
            self.runner.workflow.transition(
                campaign_id,
                "analysis_running",
                actor="duplicate_runner",
            )

    def test_stale_running_workflow_is_failed_and_paused_for_review(self):
        self.runner.discover_campaigns(
            Path("sample_data/simulated_campaigns/campaigns.json")
        )
        campaign = self.runner.activate_next_campaign()
        campaign_id = campaign["campaign_id"]
        self.runner.workflow.transition(
            campaign_id,
            "analysis_running",
            actor="pipeline_runner",
        )

        task_id = self.runner.coordinator.submit_agent_task(
            campaign_id,
            "campaign_analyst",
            "analyze_campaign",
            {"campaign_id": campaign_id},
        )
        with self.runner.coordinator.database_connections.write_transaction() as connection:
            connection.execute(
                "UPDATE tasks SET status = 'running', started_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
                (task_id,),
            )
            connection.execute(
                "UPDATE campaign_workflows SET updated_at = '2000-01-01T00:00:00+00:00' WHERE campaign_id = ?",
                (campaign_id,),
            )

        recovered = self.runner.coordinator.recover_interrupted_workflows(
            stale_after_seconds=1,
        )

        self.assertEqual(recovered, 1)
        self.assertEqual(
            self.runner.coordinator.get_active_campaign()["status"],
            "paused",
        )
        self.assertEqual(
            self.runner.workflow.get_workflow(campaign_id)["stage"],
            "needs_review",
        )
        task = next(
            item for item in self.runner.coordinator.orchestrator.list_tasks()
            if item["id"] == task_id
        )
        self.assertEqual(task["status"], "failed")
        self.assertIn("automatic retry is unsafe", task["error"])

    def test_recovery_requires_explicit_review_before_reanalysis(self):
        self.runner.discover_campaigns(
            Path("sample_data/simulated_campaigns/campaigns.json")
        )
        campaign = self.runner.activate_next_campaign()
        campaign_id = campaign["campaign_id"]
        self.runner.workflow.transition(
            campaign_id,
            "analysis_running",
            actor="pipeline_runner",
        )
        with self.runner.coordinator.database_connections.write_transaction() as connection:
            connection.execute(
                "UPDATE campaign_workflows SET stage = 'needs_review' WHERE campaign_id = ?",
                (campaign_id,),
            )
            connection.execute(
                "UPDATE campaign_queue_items SET status = 'paused' WHERE campaign_id = ?",
                (campaign_id,),
            )

        with self.assertRaises(RuntimeError):
            self.runner.process_active_campaign(
                source_path=self.root / "source.mp4",
                source_authorized=True,
            )
        result = self.runner.resume_after_review(
            campaign_id,
            reviewer="human-reviewer",
            reason="Verified interruption and authorized a fresh analysis run.",
        )
        self.assertEqual(result["status"], "resumed")
        self.assertEqual(
            self.runner.workflow.get_workflow(campaign_id)["stage"],
            "analysis",
        )

    def test_retired_agent_task_history_is_preserved_but_not_registered_at_runtime(self):
        legacy_name = "video_producer"

        self.runner.coordinator.register_agent(
            legacy_name,
            "Historical agent entry",
            lambda payload: {"status": "unused"},
        )
        self.runner.coordinator.orchestrator.submit_task(
            agent_name=legacy_name,
            task_type="historical_task",
            payload={},
        )

        database_path = self.runner.coordinator.database_connections.path
        restarted = CampaignPipelineRunner(
            DatabaseConnections(database_path)
        )

        self.assertEqual(
            {agent["name"] for agent in restarted.coordinator.orchestrator.list_agents()},
            EXPECTED_AGENTS,
        )
        with restarted.coordinator.database_connections.read_transaction() as connection:
            historical_agent = connection.execute(
                "SELECT name FROM agents WHERE name = ?",
                (legacy_name,),
            ).fetchone()
            historical_task = connection.execute(
                "SELECT agent_name FROM tasks WHERE agent_name = ?",
                (legacy_name,),
            ).fetchone()
        self.assertIsNotNone(historical_agent)
        self.assertIsNotNone(historical_task)
        self.assertNotIn(
            legacy_name,
            {agent["name"] for agent in restarted.coordinator.orchestrator.list_agents()},
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
