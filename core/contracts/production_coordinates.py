class ProductionCoordinatesContract:

    VERSION = "1.0"

    REQUIRED_SECTIONS = [
        "campaign",
        "source",
        "output",
        "editing",
        "publishing",
        "submission",
        "analysis"
    ]

    @classmethod
    def validate(cls, coordinates):

        errors = []

        if not isinstance(coordinates, dict):
            return ["Coordinates must be a dictionary."]

        if coordinates.get("schema_version") != cls.VERSION:
            errors.append("Invalid schema version.")

        # Check required sections.

        for section in cls.REQUIRED_SECTIONS:

            if not isinstance(coordinates.get(section), dict):
                errors.append(
                    f"Missing or invalid section: {section}"
                )

        if errors:
            return errors

        campaign = coordinates["campaign"]
        source = coordinates["source"]
        output = coordinates["output"]
        editing = coordinates["editing"]
        publishing = coordinates["publishing"]
        submission = coordinates["submission"]
        analysis = coordinates["analysis"]

        # Campaign information.

        for field in [
            "campaign_id",
            "campaign_key",
            "title",
            "platform"
        ]:

            value = campaign.get(field)

            if not isinstance(value, str) or not value.strip():
                errors.append(
                    f"Invalid campaign field: {field}"
                )

        # Source information.

        if source.get("reference") is not None:
            if not isinstance(source["reference"], str):
                errors.append("Invalid source reference.")

        if not isinstance(source.get("available"), bool):
            errors.append("Source availability must be boolean.")

        # Video output specifications.

        if output.get("aspect_ratio") is not None:
            if not isinstance(output["aspect_ratio"], str):
                errors.append("Invalid aspect ratio.")

        for field in [
            "min_duration_seconds",
            "max_duration_seconds",
            "max_clips_per_source"
        ]:

            value = output.get(field)

            if value is not None:
                if not isinstance(value, int) or isinstance(value, bool):
                    errors.append(f"Invalid output field: {field}")
                elif value <= 0:
                    errors.append(f"{field} must be positive.")

        minimum = output.get("min_duration_seconds")
        maximum = output.get("max_duration_seconds")

        if (
            isinstance(minimum, int)
            and not isinstance(minimum, bool)
            and isinstance(maximum, int)
            and not isinstance(maximum, bool)
            and minimum > maximum
        ):
            errors.append(
                "Minimum duration exceeds maximum duration."
            )

        if output.get("resolution") is not None:
            if not isinstance(output["resolution"], str):
                errors.append("Invalid video resolution.")

        # Editing requirements.

        for field in [
            "style",
            "music_policy"
        ]:

            value = editing.get(field)

            if value is not None and not isinstance(value, str):
                errors.append(f"Invalid editing field: {field}")

        for field in [
            "captions_required",
            "hook_required",
            "cta_required"
        ]:

            value = editing.get(field)

            if value is not None and not isinstance(value, bool):
                errors.append(f"Invalid editing field: {field}")

        for field in [
            "required_text",
            "prohibited_content",
            "required_effects"
        ]:

            value = editing.get(field)

            if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value
            ):
                errors.append(f"Invalid editing list: {field}")

        # Publishing requirements.

        platforms = publishing.get("platforms")

        if not isinstance(platforms, list) or not all(
            isinstance(item, str) for item in platforms
        ):
            errors.append("Invalid publishing platforms.")

        for field in [
            "caption_required",
            "hashtags_required"
        ]:

            value = publishing.get(field)

            if value is not None and not isinstance(value, bool):
                errors.append(f"Invalid publishing field: {field}")

        # Submission requirements.

        if submission.get("method") is not None:
            if not isinstance(submission["method"], str):
                errors.append("Invalid submission method.")

        if submission.get("draft_approval_required") is not None:
            if not isinstance(
                submission["draft_approval_required"], bool
            ):
                errors.append("Invalid draft approval requirement.")

        if submission.get("deadline") is not None:
            if not isinstance(submission["deadline"], str):
                errors.append("Invalid submission deadline.")

        # Analysis status.

        valid_statuses = [
            "ready_for_production",
            "needs_review"
        ]

        if analysis.get("status") not in valid_statuses:
            errors.append("Invalid production status.")

        for field in [
            "unknown_requirements",
            "blocking_issues"
        ]:

            value = analysis.get(field)

            if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value
            ):
                errors.append(f"Invalid analysis field: {field}")

        if analysis.get("blocking_issues") and (
            analysis.get("status") == "ready_for_production"
        ):
            errors.append(
                "Campaign cannot be production-ready with "
                "blocking issues."
            )

        return errors

    @classmethod
    def assert_valid(cls, coordinates):

        errors = cls.validate(coordinates)

        if errors:
            raise ValueError(
                "Invalid Production Coordinates: "
                + "; ".join(errors)
            )

        return True