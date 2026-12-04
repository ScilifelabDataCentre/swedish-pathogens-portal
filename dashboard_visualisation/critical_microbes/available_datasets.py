"""Read the Critical Microbes available datasets and variables files.

The files ``available_datasets.csv`` and ``variables.csv`` come from the researchers'
uploaded zip file.
"""

from typing import Any, TypedDict

import polars as pl

from dashboard_visualisation.critical_microbes.constants import (
    AVAILABLE_DATASETS_COLUMNS,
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
