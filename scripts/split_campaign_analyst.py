from pathlib import Path

path = Path("agents/campaign_analyst/agent.py")
source = path.read_text(encoding="utf-8-sig")

start = source.index("    def handle_analysis_task(self, payload):")
end = source.index("    @staticmethod\n    def _validate_recommendations(", start)

replacement = '''    def handle_analysis_task(self, payload):
        campaign_id = payload.get("campaign_id")
        system_campaign_id = payload.get("_system_campaign_id")

        if campaign_id != system_campaign_id:
            raise RuntimeError("Campaign identity verification failed.")

        active = self.coordinator.get_active_campaign()

        if active is None or active["campaign_id"] != campaign_id:
            raise RuntimeError("Campaign is not authorized for analysis.")

        # Agent 1 evaluates campaign requirements only.
        coordinates = self.analyze_campaign(active)
        analysis = coordinates["analysis"]

        requirements_status = analysis["status"]

        analysis["requirements_status"] = requirements_status
        analysis["media_analysis_status"] = "not_run"
        analysis["media_analysis_reason"] = None
        analysis["recommendation_count"] = 0
        analysis["recommendations"] = []

        # VideoProducer will complete the media-analysis fields.
        analysis["status"] = "needs_review"

        version = self.store.save(
            campaign_id=campaign_id,
            coordinates=coordinates,
            created_by=self.NAME,
        )

        if requirements_status != "ready_for_production":
            self.coordinator.pause_campaign(campaign_id)
            print("[CAMPAIGN ANALYST] Campaign requirements need review. Campaign paused.")

        report = {
            "campaign_id": campaign_id,
            "coordinates_version": version,
            "status": analysis["status"],
            "unknown_requirements": analysis["unknown_requirements"],
            "blocking_issues": analysis["blocking_issues"],
            "requirements_status": requirements_status,
            "media_analysis_status": "not_run",
            "media_analysis_reason": None,
            "recommendation_count": 0,
        }

        print("\\n[CAMPAIGN ANALYST] Requirements analysis completed.")
        print(f"Requirements status: {requirements_status}")
        print(f"Coordinates version: {version}")
        print("Media analysis: delegated to VideoProducer")

        return report

'''

updated = source[:start] + replacement + source[end:]
compile(updated, str(path), "exec")
path.write_text(updated, encoding="utf-8")
print("Campaign Analyst handler replaced. Syntax OK.")
