"""Available datasets table for the Critical Microbes dashboard.

This is the file ``available_datasets.csv`` in the researchers uploaded zip file.
"""

import re
from collections.abc import Mapping
from typing import Any

import polars as pl
import structlog
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils.html import format_html

from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_COLUMNS
from dashboard_visualisation.utils.uploads import SourceFile, read_csv_dataframe

LOGGER = structlog.get_logger(__name__)


def read_available_datasets(source_file: SourceFile) -> list[dict[str, Any]]:
    """Read the available datasets into table rows, stored with the dashboard data."""
    data = read_csv_dataframe(source_file, columns=list(AVAILABLE_DATASETS_COLUMNS))
    data = data.cast(pl.String).fill_null("")

    rows = data.to_dicts()
    for row in rows:
        # Shown with consistent spacing, e.g. "1997,1998 - 2001" as "1997, 1998-2001".
        row["Year coverage"] = row["Year coverage"].replace(" ", "").replace(",", ", ")

        # Documentation links should always use https
        url = row["Documentation"].strip()
        if url:
            # standardise the URL to https, even if user used e.g. http or HTTPS or no scheme.
            url = "https://" + re.sub(r"^https?://", "", url, flags=re.IGNORECASE)
            try:
                URLValidator(schemes=["https"])(url)
            except ValidationError:
                LOGGER.warning(
                    "critical_microbes.invalid_documentation_url",
                    dataset=row["Dataset / register"],
                    url=row["Documentation"],
                )
                url = ""
        row["Documentation"] = url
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
    """Return display cells in column order, with the documentation as a link."""
    table: list[list[str]] = []
    for row in rows:
        cells = []
        for column in AVAILABLE_DATASETS_COLUMNS:
            if column == "Documentation":
                cells.append(documentation_link(row[column]))
            else:
                cells.append(row[column])
        table.append(cells)
    return table


def documentation_link(url: str) -> str:
    """Link to the provider's documentation."""
    if url == "":
        return ""
    return format_html('<a class="link" href="{}" target="_blank" rel="noopener">Link</a>', url)
