from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.orchestrator import Orchestrator


def test_agent(payload):

    print("[TEST AGENT] Processing received information...")

    return {
        "message": "Agent execution successful.",
        "received_data": payload,
        "result": "SUCCESS"
    }


def main():

    print("\n=== AI CLIPPING AGENT TEST ===\n")

    with TemporaryDirectory(prefix="orchestrator_test_") as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()
        create_new_database(database)

        connections = DatabaseConnections(database)
        orchestrator = Orchestrator(connections)

        orchestrator.register_agent(
            name="test_agent",
            description="Temporary agent for system testing.",
            handler=test_agent
        )

        task_id = orchestrator.submit_task(
            agent_name="test_agent",
            task_type="system_test",
            payload={
                "project": "AI Clipping Agent",
                "operation": "Test task execution"
            }
        )

        result = orchestrator.run_task(task_id)

        print("\n=== EXECUTION RESULT ===")

        print(result)

        print("\n=== REGISTERED AGENTS ===")

        for agent in orchestrator.list_agents():
            print(agent["name"])

        print("\n=== TEST FINISHED ===")

        if result["status"] != "completed":
            raise SystemExit("TEST FAILED")

        print("ALL CHECKS PASSED.")


if __name__ == "__main__":
    main()
