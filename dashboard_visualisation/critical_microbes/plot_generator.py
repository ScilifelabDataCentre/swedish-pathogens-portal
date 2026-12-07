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
    """Generate the map, key numbers, available datasets, their filter values and summary."""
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

    key_numbers = get_critical_microbes_key_numbers(
        region_status=data,
        datasets=datasets,
        categories=dataset_categories,
        providers=dataset_providers,
    )

    return {
        "critical_microbes_request_status_map": figure_to_json(fig),
        "critical_microbes_key_numbers": key_numbers,
        "critical_microbes_available_datasets": datasets,
        "critical_microbes_dataset_categories": dataset_categories,
        "critical_microbes_dataset_providers": dataset_providers,
    }


class KPI(TypedDict):
    """A number and its label, shown as a tile, e.g. 11 "Under review" or 44 "Datasets"."""

    label: str
    count: int


class KeyNumbers(TypedDict):
    """The tiles of the regions' data request status and of the available datasets table."""

    regions: list[KPI]
    datasets: list[KPI]


def get_critical_microbes_key_numbers(
    region_status: pl.DataFrame,
    datasets: list[dict[str, Any]],
    categories: list[str],
    providers: list[str],
) -> KeyNumbers:
    """Return the key numbers (KPIs) to be shown as tiles.

    - regions is the number of regions at each data request status.
    - datasets is 4 KPIs descrbing the shape of the available datasets table.
    """
    regions: list[KPI] = []
    for status in DATA_STATUSES:
        count = region_status.filter(pl.col("status") == status.in_swedish).height
        regions.append({"label": status.in_english, "count": count})
    return {
        "regions": regions,
        "datasets": [
            {"label": "Datasets", "count": len(datasets)},
            {"label": "Variables", "count": sum(len(row["Variables"]) for row in datasets)},
            {"label": "Providers", "count": len(providers)},
            {"label": "Categories", "count": len(categories)},
        ],
    }
