"""Generate plots for the CRITICAL Microbes dashboard visualisation."""

from typing import Any, TypedDict

import polars as pl

from dashboard_visualisation.critical_microbes.constants import DATA_STATUSES, REQUIRED_COLUMNS
from dashboard_visualisation.critical_microbes.request_status_map_plot import (
    get_critical_microbes_request_status_map_plot,
)
from dashboard_visualisation.utils.plotly import figure_to_json
from dashboard_visualisation.utils.uploads import SourceFile, read_csv_dataframe


def generate_figures(source_file: SourceFile) -> dict[str, Any]:
    """Generate Plotly figures and key numbers for the CRITICAL Microbes dashboard."""
    data = read_csv_dataframe(source_file, columns=list(REQUIRED_COLUMNS))
    fig = get_critical_microbes_request_status_map_plot(data)
    return {
        "critical_microbes_request_status_map": figure_to_json(fig),
        "critical_microbes_key_numbers": get_critical_microbes_key_numbers(data),
    }


class KeyNumber(TypedDict):
    """A data request status and the number of regions at it."""

    status: str
    count: int


def get_critical_microbes_key_numbers(data: pl.DataFrame) -> list[KeyNumber]:
    """Return the counts of the number of regions at each data request status."""
    key_numbers: list[KeyNumber] = []
    for status in DATA_STATUSES:
        count = data.filter(pl.col("status") == status.in_swedish).height
        key_numbers.append({"status": status.in_english, "count": count})
    return key_numbers
