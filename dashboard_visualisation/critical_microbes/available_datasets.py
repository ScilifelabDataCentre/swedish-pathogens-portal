"""Available datasets table for the Critical Microbes dashboard.

Built from the files ``available_datasets.csv`` and ``variables.csv`` in the researchers
uploaded zip file.
"""

from collections.abc import Mapping
from typing import Any, TypedDict

import polars as pl
from django.template.loader import render_to_string
from django.utils.safestring import SafeString

from dashboard_visualisation.critical_microbes.constants import (
    AVAILABLE_DATASETS_COLUMNS,
    AVAILABLE_DATASETS_HEADERS,
    VARIABLES_COLUMNS,
)
from dashboard_visualisation.utils.uploads import SourceFile, read_csv_dataframe


class VariableRow(TypedDict):
    """Required/used columns from variables.csv. It describes a variable in a given dataset."""

    name: str
    data_type: str
    description: str


def read_available_datasets(
    datasets_file: SourceFile, variables_file: SourceFile
) -> list[dict[str, Any]]:
    """Read and process the available datasets and the corresponding variables file contents.

    Output the table rows for the available datasets table.
    """
    datasets = read_csv_dataframe(
        source_file=datasets_file, columns=list(AVAILABLE_DATASETS_COLUMNS)
    )
    datasets = datasets.cast(pl.String).fill_null("")

    variables = read_csv_dataframe(source_file=variables_file, columns=list(VARIABLES_COLUMNS))
    variables = variables.cast(pl.String).fill_null("")
    all_variables = variables.to_dicts()

    rows = datasets.to_dicts()
    for row in rows:
        dataset_variables: list[VariableRow] = []
        for variable in all_variables:
            if variable["Short name"] == row["Short name"]:
                dataset_variables.append(
                    {
                        "name": variable["Variable"],
                        "data_type": variable["Data type"],
                        "description": variable["Description"],
                    }
                )
        row["Variables"] = dataset_variables

        # Shown with consistent spacing, e.g. "1997,1998 - 2001" as "1997, 1998-2001".
        row["Year coverage"] = row["Year coverage"].replace(" ", "").replace(",", ", ")
    return rows


def select_datasets(rows: list[dict[str, Any]], params: Mapping[str, str]) -> list[dict[str, Any]]:
    """Keep only the rows matching the chosen category and provider."""
    category = params.get("category", "")
    provider = params.get("provider", "")

    selected = rows
    if category:
        selected = [row for row in selected if row["Category"] == category]
    if provider:
        selected = [row for row in selected if row["Provider"] == provider]
    return selected


def table_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """Return display cells in column order.

    The "Variables" cell is a button opening a modal listing them.
    The modal's text is part of the cell, so the table search also matches variables.
    """
    table: list[list[str]] = []
    for row in rows:
        cells = []
        for column in AVAILABLE_DATASETS_HEADERS:
            if column == "Variables":
                modal_html = _variables_modal(
                    dataset=row["Dataset / register"], variables=row[column]
                )
                cells.append(modal_html)
            else:
                cells.append(row[column])
        table.append(cells)
    return table


def _variables_modal(dataset: str, variables: list[VariableRow]) -> SafeString:
    """Return the HTML for the "View N" button and the modal it opens, or "N/A" if no variables."""
    return render_to_string(
        template_name="cms/pages/critical_microbes/partials/variables_modal.html",
        context={"dataset": dataset, "variables": variables},
    )
