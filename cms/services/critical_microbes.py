"""Service functions for the Critical Microbes dashboard pages."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.http import HttpRequest
from django.template.loader import render_to_string
from django.utils.safestring import SafeString

from cms.services.data_table import get_table_context
from dashboard_visualisation.critical_microbes.available_datasets import VariableRow
from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_HEADERS

if TYPE_CHECKING:
    from cms.snippets.dashboard_data import DashboardData


@dataclass(frozen=True)
class AvailableDatasetsTable:
    """The available datasets table and its filter checkboxes, for the html template."""

    table: dict[str, Any]  # From get_table_context; the shared partial reads it as "t".
    categories: list[str]
    providers: list[str]
    selected_categories: list[str]
    selected_providers: list[str]


def available_datasets_context(
    request: HttpRequest, dashboard_data: DashboardData | None, table_url: str
) -> AvailableDatasetsTable | None:
    """Build the available datasets table. Return None if no datasets CSV has been uploaded.

    Search and pagination are handled by get_table_context.
    Category and provider filters are handled by _select_datasets.
    """
    if dashboard_data is None:
        return None
    rows = dashboard_data.data.get("critical_microbes_available_datasets", [])
    if not rows:
        return None

    categories = dashboard_data.data.get("critical_microbes_dataset_categories", [])
    providers = dashboard_data.data.get("critical_microbes_dataset_providers", [])
    selected_categories = request.GET.getlist("category")
    selected_providers = request.GET.getlist("provider")
    selected_rows = _select_datasets(
        rows=rows, categories=selected_categories, providers=selected_providers
    )
    table = get_table_context(
        request=request,
        rows=_table_rows(selected_rows),
        headers=list(AVAILABLE_DATASETS_HEADERS),
        caption="",
        table_url=table_url,
        table_id="available-datasets",
    )

    return AvailableDatasetsTable(
        table=table,
        categories=categories,
        providers=providers,
        selected_categories=selected_categories or categories,
        selected_providers=selected_providers or providers,
    )


def _select_datasets(
    rows: list[dict[str, Any]], categories: list[str], providers: list[str]
) -> list[dict[str, Any]]:
    """Keep only the rows in the ticked categories and providers. Nothing ticked keeps all."""
    selected = rows
    if categories:
        selected = [row for row in selected if row["Category"] in categories]
    if providers:
        selected = [row for row in selected if row["Provider"] in providers]
    return selected


def _table_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """Return display cells in column order.

    The "Variables" cell is a button that opens a modal listing all variables for that dataset/row.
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
    """Return the HTML for the variable count button and its modal, or "N/A" if no variables."""
    return render_to_string(
        template_name="cms/pages/critical_microbes/partials/variables_modal.html",
        context={"dataset": dataset, "variables": variables},
    )
