from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.orchestration.workflow_manager import WorkflowManager


def main():

    print("\n=== WORKFLOW MANAGER TEST ===\n")

    with TemporaryDirectory(
        prefix="workflow_test_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        workflow = WorkflowManager(system.database_connections)

        # Create two campaigns.

        first = system.discover_campaign(
            "WORKFLOW-001",
            "SIMULATED",
            "First Campaign"
        )

        second = system.discover_campaign(
            "WORKFLOW-002",
            "SIMULATED",
            "Second Campaign"
        )

        first_id = first["campaign"]["campaign_id"]
        second_id = second["campaign"]["campaign_id"]

        # Register both workflows.

        workflow.register_campaign(first_id)
        workflow.register_campaign(second_id)

        print("STEP 1: Two workflows registered.")

        # Activate first campaign.

        active = system.start_next_campaign()

        assert active["campaign_id"] == first_id

        print("STEP 2: First campaign activated.")
        # Register and execute a real test task.

        def test_handler(payload):

            return {
                "result": "Workflow test task completed."
            }

        system.register_agent(
            "workflow_test_agent",
            "Temporary workflow test agent.",
            test_handler
        )

        task_id = system.submit_agent_task(
            campaign_id=first_id,
            agent_name="workflow_test_agent",
            task_type="workflow_test",
            payload={}
        )

        task_result = system.run_agent_task(
            first_id,
            task_id
        )

        assert task_result["status"] == "completed"

        print("PASS: Campaign task completed.")

        # Follow normal workflow.

        stages = [
            "analysis",
            "production",
            "quality_check",
            "awaiting_approval",
            "publishing_preparation",
            "awaiting_publication",
            "completed"
        ]

        for stage in stages:

            workflow.transition(
                first_id,
                stage,
                actor="integration_test"
            )

        print("PASS: First campaign completed its workflow.")

        # Verify second cannot progress.

        try:

            workflow.transition(
                second_id,
                "analysis"
            )

            raise AssertionError(
                "Waiting campaign progressed without the lock."
            )

        except RuntimeError:

            print("PASS: Waiting campaign progression blocked.")

        # Verify database reconnection.

        reopened = WorkflowManager(system.database_connections)

        saved = reopened.get_workflow(first_id)

        assert saved["stage"] == "completed"

        assert saved["revision"] == 8

        print("PASS: Workflow persisted.")

        # Verify transition history.

        history = reopened.get_history(first_id)

        assert len(history) == 8

        print("PASS: Full transition history preserved.")

        # Release first campaign.

        system.complete_campaign(first_id)

        # Activate second.

        active = system.start_next_campaign()

        assert active["campaign_id"] == second_id

        workflow.transition(
            second_id,
            "analysis",
            actor="integration_test"
        )

        assert workflow.get_workflow(second_id)["stage"] == "analysis"

        print("PASS: Second campaign activated in order.")

        print("\n=== FINAL RESULTS ===")

        print("Workflow persistence: PASSED")

        print("Stage transitions: PASSED")

        print("Invalid progression protection: PASSED")

        print("Execution lock protection: PASSED")

        print("Transition history: PASSED")

        print("Sequential campaign progression: PASSED")

        print("\nALL WORKFLOW MANAGER TESTS PASSED.")


if __name__ == "__main__":
    main()
