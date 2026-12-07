"""Generate plots for the Critical Microbes dashboard visualisation."""

import io
from typing import Any, TypedDict

import polars as pl

from dashboard_visualisation.critical_microbes.available_datasets import read_available_datasets
from dashboard_visualisation.critical_microbes.constants import DATA_STATUSES, REGION_STATUS_COLUMNS
from dashboard_visualisation.critical_microbes.request_status_map_plot import (
    get_critical_microbes_request_status_map_plot,
)
from dashboard_visualisation.utils.plotly import figure_to_json
from dashboard_visualisation.utils.uploads import (
    SourceFile,
    read_csv_dataframe,
    read_zip_files,
)


def generate_figures(source_file: SourceFile) -> dict[str, Any]:
    """Generate the map, key numbers, available datasets and their filter values from the zip."""
    files = read_zip_files(source_file)
    region_status_csv = io.BytesIO(files["region_status.csv"])
    available_datasets_csv = io.BytesIO(files["available_datasets.csv"])
    variables_csv = io.BytesIO(files["variables.csv"])

    data = read_csv_dataframe(region_status_csv, columns=list(REGION_STATUS_COLUMNS))
    fig = get_critical_microbes_request_status_map_plot(data)
    datasets = read_available_datasets(
        datasets_file=available_datasets_csv, variables_file=variables_csv
    )

    # The possible values for the table's checkbox filters.
    dataset_categories = sorted({row["Category"] for row in datasets} - {""})
    dataset_providers = sorted({row["Provider"] for row in datasets} - {""})

    return {
        "critical_microbes_request_status_map": figure_to_json(fig),
        "critical_microbes_key_numbers": get_critical_microbes_key_numbers(data),
        "critical_microbes_available_datasets": datasets,
        "critical_microbes_dataset_categories": dataset_categories,
        "critical_microbes_dataset_providers": dataset_providers,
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
