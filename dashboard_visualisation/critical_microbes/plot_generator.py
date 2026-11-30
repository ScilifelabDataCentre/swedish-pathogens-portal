"""Generate plots for the CRITICAL Microbes dashboard visualisation."""

from typing import Any

from dashboard_visualisation.critical_microbes.constants import REQUIRED_COLUMNS
from dashboard_visualisation.critical_microbes.request_status_map_plot import (
    get_critical_microbes_request_status_map_plot,
)
from dashboard_visualisation.utils.plotly import figure_to_json
from dashboard_visualisation.utils.uploads import SourceFile, read_csv_dataframe


def generate_figures(source_file: SourceFile) -> dict[str, Any]:
    """Generate Plotly figures for the CRITICAL Microbes dashboard."""
    data = read_csv_dataframe(source_file, columns=list(REQUIRED_COLUMNS))
    fig = get_critical_microbes_request_status_map_plot(data)
    return {"critical_microbes_request_status_map": figure_to_json(fig)}
