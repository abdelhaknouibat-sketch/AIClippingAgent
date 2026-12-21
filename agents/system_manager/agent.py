from core.orchestration.campaign_coordinator import CampaignCoordinator

from core.monitoring.system_monitor import SystemMonitor


class SystemManager:

    NAME = "system_manager"

    def __init__(self, coordinator):

        self.coordinator = coordinator

        self.monitor = SystemMonitor(
            coordinator.database_connections
        )

    def register(self):

        self.coordinator.register_agent(

            name=self.NAME,

            description=(
                "Supervises the system, monitors agent activity, "
                "tracks campaign performance and recommends "
                "operational improvements."
            ),

            handler=self.handle_monitoring_task

        )

    def submit_monitoring_task(self):

        return self.coordinator.orchestrator.submit_task(

            agent_name=self.NAME,

            task_type="system_health_check",

            payload={}

        )

    def handle_monitoring_task(self, payload):

        print("\n[SYSTEM MANAGER] Starting system assessment.")

        report = self.monitor.generate_report(
            registered_agents=self.coordinator.orchestrator.list_agents()
        )

        return {

            "status": "monitoring_completed",

            "health_status": report["health_status"],

            "report_id": report["report_id"],

            "report": report

        }

    def get_latest_report(self):

        return self.monitor.get_latest_report()
