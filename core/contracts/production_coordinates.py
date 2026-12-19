import math
import re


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
    def validate(cls, coordinates, *, allow_legacy=False):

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

        requirements_status = analysis.get("requirements_status")
        if (
            requirements_status not in valid_statuses
            and (requirements_status is not None or not allow_legacy)
        ):
            errors.append("Invalid requirements readiness status.")

        media_analysis_status = analysis.get("media_analysis_status")
        if (
            media_analysis_status not in (
                "completed",
                "needs_review",
                "not_run",
            )
            and (media_analysis_status is not None or not allow_legacy)
        ):
            errors.append("Invalid media-analysis status.")

        media_analysis_reason = analysis.get("media_analysis_reason")
        if (
            media_analysis_reason is not None
            and not isinstance(media_analysis_reason, str)
        ):
            errors.append("Invalid media-analysis reason.")

        source_analysis = analysis.get("source_analysis")
        source_duration = None
        if source_analysis is not None:
            if not isinstance(source_analysis, dict):
                errors.append("Invalid source-analysis record.")
            else:
                source_duration = source_analysis.get("duration_seconds")
                if source_duration is not None and (
                    not cls._is_finite_number(source_duration)
                    or source_duration <= 0
                ):
                    errors.append("Invalid inspected source duration.")

                inspected_path = source_analysis.get("file_path")
                if inspected_path is not None and (
                    not isinstance(inspected_path, str)
                    or not inspected_path.strip()
                ):
                    errors.append("Invalid inspected source path.")

                inspected_size = source_analysis.get("file_size_bytes")
                if inspected_size is not None and (
                    not isinstance(inspected_size, int)
                    or isinstance(inspected_size, bool)
                    or inspected_size <= 0
                ):
                    errors.append("Invalid inspected source file size.")

        recommendations = analysis.get("recommendations")
        if recommendations is None and not allow_legacy:
            errors.append("Analysis recommendations must be a list.")
        if recommendations is not None:
            if not isinstance(recommendations, list):
                errors.append("Recommendations must be a list.")
            else:
                maximum_clips = output.get("max_clips_per_source")
                if (
                    isinstance(maximum_clips, int)
                    and not isinstance(maximum_clips, bool)
                    and len(recommendations) > maximum_clips
                ):
                    errors.append(
                        "Recommendations exceed the maximum clip count."
                    )

                minimum = output.get("min_duration_seconds")
                maximum = output.get("max_duration_seconds")

                for index, recommendation in enumerate(
                    recommendations,
                    start=1,
                ):
                    if not isinstance(recommendation, dict):
                        errors.append(
                            f"Invalid recommendation structure at index {index}."
                        )
                        continue

                    start = recommendation.get("start_seconds")
                    duration = recommendation.get("duration_seconds")

                    if (
                        not cls._is_finite_number(start)
                        or start < 0
                    ):
                        errors.append(
                            f"Invalid recommendation start at index {index}."
                        )
                        continue

                    if (
                        not cls._is_finite_number(duration)
                        or duration <= 0
                    ):
                        errors.append(
                            f"Invalid recommendation duration at index {index}."
                        )
                        continue

                    if (
                        isinstance(minimum, int)
                        and not isinstance(minimum, bool)
                        and duration < minimum
                    ):
                        errors.append(
                            f"Recommendation {index} is below the minimum duration."
                        )

                    if (
                        isinstance(maximum, int)
                        and not isinstance(maximum, bool)
                        and duration > maximum
                    ):
                        errors.append(
                            f"Recommendation {index} exceeds the maximum duration."
                        )

                    calculated_end = start + duration
                    if (
                        cls._is_finite_number(source_duration)
                        and calculated_end > source_duration
                    ):
                        errors.append(
                            f"Recommendation {index} exceeds source duration."
                        )

                    end = recommendation.get("end_seconds")
                    if end is not None and (
                        not cls._is_finite_number(end)
                        or end <= start
                        or not math.isclose(
                            end,
                            calculated_end,
                            rel_tol=1e-6,
                            abs_tol=1e-3,
                        )
                        or (
                            cls._is_finite_number(source_duration)
                            and end > source_duration
                        )
                    ):
                        errors.append(
                            f"Invalid recommendation end at index {index}."
                        )

        recommendation_count = analysis.get("recommendation_count")
        if recommendation_count is not None:
            if (
                not isinstance(recommendation_count, int)
                or isinstance(recommendation_count, bool)
                or recommendation_count < 0
            ):
                errors.append("Invalid recommendation count.")
            elif isinstance(recommendations, list) and (
                recommendation_count != len(recommendations)
            ):
                errors.append("Recommendation count does not match the list.")

        source_identity = analysis.get("source_identity")
        if source_identity is not None:
            if not isinstance(source_identity, dict):
                errors.append("Invalid source identity record.")
            else:
                identity_path = source_identity.get("path")
                identity_hash = source_identity.get("sha256")
                identity_size = source_identity.get("size_bytes")

                if not isinstance(identity_path, str) or not identity_path.strip():
                    errors.append("Invalid source identity path.")

                if (
                    not isinstance(identity_hash, str)
                    or re.fullmatch(r"[0-9a-f]{64}", identity_hash) is None
                ):
                    errors.append("Invalid source identity SHA-256.")

                if (
                    not isinstance(identity_size, int)
                    or isinstance(identity_size, bool)
                    or identity_size <= 0
                ):
                    errors.append("Invalid source identity size.")

                if (
                    isinstance(source_analysis, dict)
                    and source_analysis.get("file_path") is not None
                    and identity_path != source_analysis.get("file_path")
                ):
                    errors.append(
                        "Source identity path does not match inspected media."
                    )

                if (
                    isinstance(source_analysis, dict)
                    and source_analysis.get("file_size_bytes") is not None
                    and identity_size != source_analysis.get("file_size_bytes")
                ):
                    errors.append(
                        "Source identity size does not match inspected media."
                    )

        coordinates_version = coordinates.get("coordinates_version")
        if coordinates_version is not None and (
            not isinstance(coordinates_version, int)
            or isinstance(coordinates_version, bool)
            or coordinates_version < 1
        ):
            errors.append("Invalid coordinates version.")

        if (
            analysis.get("status") == "ready_for_production"
            and not allow_legacy
        ):
            if analysis.get("unknown_requirements"):
                errors.append(
                    "Production-ready coordinates cannot contain unknown requirements."
                )

            if requirements_status != "ready_for_production":
                errors.append(
                    "Production-ready coordinates require ready campaign requirements."
                )

            if media_analysis_status != "completed":
                errors.append(
                    "Production-ready coordinates require completed media analysis."
                )

            if not isinstance(recommendations, list) or not recommendations:
                errors.append(
                    "Production-ready coordinates require clip recommendations."
                )

            for field in (
                "aspect_ratio",
                "min_duration_seconds",
                "max_duration_seconds",
                "resolution",
                "max_clips_per_source",
            ):
                if output.get(field) is None:
                    errors.append(
                        f"Production-ready coordinates require output.{field}."
                    )

            if source.get("available") is not True:
                errors.append(
                    "Production-ready coordinates require an available source."
                )

            if (
                not isinstance(source_analysis, dict)
                or not cls._is_finite_number(source_duration)
                or source_duration <= 0
            ):
                errors.append(
                    "Production-ready coordinates require an inspected source duration."
                )

            if not isinstance(source_identity, dict):
                errors.append(
                    "Production-ready coordinates require a source identity."
                )

            if output.get("aspect_ratio") is not None:
                ratio_match = (
                    re.fullmatch(r"(\d+):(\d+)", output["aspect_ratio"])
                    if isinstance(output["aspect_ratio"], str)
                    else None
                )
                if (
                    ratio_match is None
                    or int(ratio_match.group(1)) <= 0
                    or int(ratio_match.group(2)) <= 0
                ):
                    errors.append("Invalid production aspect ratio.")

            if output.get("resolution") is not None:
                resolution_match = (
                    re.fullmatch(r"(\d+)x(\d+)", output["resolution"])
                    if isinstance(output["resolution"], str)
                    else None
                )
                if resolution_match is None:
                    errors.append("Invalid production resolution.")
                else:
                    width, height = map(int, resolution_match.groups())
                    if (
                        width <= 0
                        or height <= 0
                        or width % 2
                        or height % 2
                    ):
                        errors.append(
                            "Production resolution dimensions must be positive even numbers."
                        )

            if (
                isinstance(recommendations, list)
                and isinstance(analysis.get("review_items"), list)
                and analysis["review_items"]
            ):
                errors.append(
                    "Production-ready coordinates cannot contain pending review items."
                )

        if (
            isinstance(output.get("aspect_ratio"), str)
            and isinstance(output.get("resolution"), str)
            and re.fullmatch(r"\d+:\d+", output["aspect_ratio"])
            and re.fullmatch(r"\d+x\d+", output["resolution"])
        ):
            ratio_width, ratio_height = map(
                int,
                output["aspect_ratio"].split(":"),
            )
            resolution_width, resolution_height = map(
                int,
                output["resolution"].split("x"),
            )
            if (
                ratio_width > 0
                and ratio_height > 0
                and resolution_width > 0
                and resolution_height > 0
                and ratio_width * resolution_height
                != ratio_height * resolution_width
            ):
                errors.append(
                    "Production resolution does not match the required aspect ratio."
                )

        return errors

    @staticmethod
    def _is_finite_number(value):

        return (
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
        )

    @classmethod
    def assert_valid(cls, coordinates, *, allow_legacy=False):

        errors = cls.validate(coordinates, allow_legacy=allow_legacy)

        if errors:
            raise ValueError(
                "Invalid Production Coordinates: "
                + "; ".join(errors)
            )

        return True
