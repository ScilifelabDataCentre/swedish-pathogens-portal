"""Check if the data is valid for the dashboard visualisation."""

from dashboard_visualisation.critical_microbes.constants import REQUIRED_COLUMNS


def validate_source_columns(columns: list[str]) -> str | None:
    """Validate that the uploaded file has the expected columns for this dashboard."""
    missing_columns = set(REQUIRED_COLUMNS) - set(columns)
    if missing_columns:
        return f"Missing columns: {', '.join(sorted(missing_columns))}"
    return None
