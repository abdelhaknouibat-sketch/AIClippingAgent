from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.publishing.approval_manager import ApprovalManager
from core.publishing.publishing_manager import PublishingManager
from core.monitoring.system_monitor import SystemMonitor

from agents.system_manager.agent import SystemManager


def dummy_agent(payload):

    return {
        "status": "success"
    }


def main():

    print("\n=== SYSTEM MANAGER TEST ===\n")

    with TemporaryDirectory(
        prefix="system_manager_test_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        # STEP 1: Prepare monitoring tables.

        ApprovalManager(system.database_connections)
        PublishingManager(system.database_connections)

        print("STEP 1: Monitoring database prepared.")

        # STEP 2: Register a test agent.

        system.register_agent(
            "campaign_hunter",
            "Test campaign discovery agent.",
            dummy_agent
        )

        # STEP 3: Create two campaigns.

        system.discover_campaign(
            "MONITOR-001",
            "SIMULATED",
            "Active Monitoring Campaign"
        )

        system.discover_campaign(
            "MONITOR-002",
            "SIMULATED",
            "Waiting Monitoring Campaign"
        )

        active = system.start_next_campaign()

        assert active["campaign_key"] == "MONITOR-001"

        print("STEP 2: Campaign statuses established.")

        # STEP 4: Register System Manager.

        manager = SystemManager(system)

        manager.register()

        print("STEP 3: System Manager registered.")

        # STEP 5: Request monitoring.

        task_id = manager.submit_monitoring_task()

        result = system.orchestrator.run_task(task_id)

        assert result["status"] == "completed"

        report = result["result"]["report"]

        print("STEP 4: Monitoring report generated.")

        # STEP 6: Verify agent monitoring.

        assert report["agent_count"] == 2

        assert report["health_status"] == "operational"

        assert report["database_integrity"] == "ok"

        print("PASS: Registered agents identified.")

        print("PASS: Database integrity verified.")

        # STEP 7: Verify campaign monitoring.

        assert report["active_campaign"]["campaign_key"] == (
            "MONITOR-001"
        )

        assert report["campaign_statuses"]["active"] == 1

        assert report["campaign_statuses"]["queued"] == 1

        assert len(report["queued_campaigns"]) == 1

        print("PASS: Active campaign identified.")

        print("PASS: Waiting campaign identified.")

        # STEP 8: Verify task monitoring.

        assert report["task_statuses"]["running"] == 1

        print("PASS: Task execution monitored.")

        # STEP 9: Verify report persistence.

        reopened_monitor = SystemMonitor(system.database_connections)

        saved_report = reopened_monitor.get_latest_report()

        assert saved_report is not None

        assert saved_report["health_status"] == "operational"

        assert saved_report["report_id"] == report["report_id"]

        print("PASS: Monitoring report persisted.")

        # STEP 10: Verify execution lock remains intact.

        current = system.get_active_campaign()

        assert current["campaign_id"] == active["campaign_id"]

        print("PASS: Campaign execution lock preserved.")

        print("\n=== FINAL RESULTS ===")

        print("Agent monitoring: PASSED")

        print("Campaign monitoring: PASSED")

        print("Task monitoring: PASSED")

        print("Database integrity: PASSED")

        print("Report persistence: PASSED")

        print("Execution lock protection: PASSED")

        print("\nALL SYSTEM MANAGER TESTS PASSED.")


if __name__ == "__main__":
    main()
