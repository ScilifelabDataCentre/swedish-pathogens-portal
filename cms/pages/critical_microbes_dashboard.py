"""Wagtail page for the Critical Microbes dashboard."""

from dataclasses import dataclass
from typing import Any

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from wagtail.admin.panels import FieldPanel
from wagtail.blocks import RichTextBlock, StaticBlock
from wagtail.contrib.routable_page.models import RoutablePageMixin, path
from wagtail.fields import StreamField
from wagtail.search import index

from cms.blocks import (
    AlertBlock,
    CollapsibleBlock,
    DataTableBlock,
    LastUpdatedBlock,
    PlotlyFigureBlock,
    StaticFigureBlock,
)
from cms.pages.dashboard import DashboardPage
from cms.services.data_table import get_table_context
from dashboard_visualisation.critical_microbes.available_datasets import (
    select_datasets,
    table_rows,
)
from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_HEADERS


@dataclass(frozen=True)
class AvailableDatasetsTable:
    """The available datasets table and its filter checkboxes, for the template."""

    table: dict[str, Any]  # From get_table_context; the shared partial reads it as "t".
    categories: list[str]
    providers: list[str]
    selected_categories: list[str]
    selected_providers: list[str]


class CriticalMicrobesDashboardPage(RoutablePageMixin, DashboardPage):
    """Wagtail page for the Critical Microbes dashboard.

    Sub-classed from DashboardPage to inherit the card fields, keywords, related topics and
    the dashboard data. It has its own 'critical_microbes_content' StreamField, which adds
    the Critical Microbes key numbers and available datasets table to the standard dashboard
    blocks. The 'content' field from the parent class is not used.

    Attributes:
        critical_microbes_content (StreamField): Main content of the page: text, figures,
            alerts, the key numbers and the available datasets table.
    """

    template = "cms/pages/critical_microbes/critical_microbes_dashboard.html"
    parent_page_types = ["cms.DashboardIndexPage"]
    subpage_types = []
    max_count = 1

    critical_microbes_content = StreamField(
        [
            ("text", RichTextBlock()),
            ("alert", AlertBlock()),
            ("collapsible", CollapsibleBlock()),
            ("data_table", DataTableBlock()),
            ("last_updated", LastUpdatedBlock()),
            ("plotly_figure", PlotlyFigureBlock()),
            ("static_figure", StaticFigureBlock()),
            (
                "key_numbers",
                StaticBlock(
                    admin_text=(
                        "Shows the number of regions at each data request status, "
                        "counted from the uploaded region status CSV."
                    ),
                    template="cms/pages/critical_microbes/partials/key_numbers.html",
                ),
            ),
            (
                "available_datasets",
                StaticBlock(
                    admin_text=(
                        "Shows the searchable table of available datasets, "
                        "from the uploaded available datasets CSV."
                    ),
                    template="cms/pages/critical_microbes/partials/available_datasets.html",
                ),
            ),
        ],
        blank=False,
        block_counts={"key_numbers": {"max_num": 1}, "available_datasets": {"max_num": 1}},
    )

    search_fields = DashboardPage.search_fields + [
        index.SearchField("critical_microbes_content"),
        index.AutocompleteField("critical_microbes_content"),
    ]

    # Replaces the parent's unused "content" field.
    content_panels = DashboardPage.content_panels[:-1] + [
        FieldPanel(
            "critical_microbes_content",
            help_text="Main content: text, key numbers, datasets table, figures, and alerts.",
        ),
    ]

    class Meta:
        """Meta options for the CriticalMicrobesDashboardPage model."""

        verbose_name = "Critical Microbes Dashboard"

    def get_context(self, request: HttpRequest) -> dict[str, Any]:
        """Add the available datasets table to the dashboard context."""
        context = super().get_context(request)
        context["available_datasets"] = self._available_datasets_context(request)
        return context

    @path("datasets/", name="available_datasets_table")
    def available_datasets_table(self, request: HttpRequest) -> HttpResponse:
        """Serve the available datasets table content partial.

        Raises:
            Http404: If no available_datasets.csv has been uploaded.
        """
        available_datasets = self._available_datasets_context(request)
        if available_datasets is None:
            raise Http404("No available datasets information has been uploaded")
        return render(
            request,
            "cms/components/data_table_content.html",
            {"t": available_datasets.table},
        )

    def _available_datasets_context(self, request: HttpRequest) -> AvailableDatasetsTable | None:
        """Build the table. Return None if no available datasets CSV has been uploaded.

        Search and pagination are handled by get_table_context.
        Category and provider filters are handled by select_datasets.
        """
        upload = self.dashboard_data
        rows = upload.data.get("critical_microbes_available_datasets", []) if upload else []
        if not rows:
            return None

        selected_categories = request.GET.getlist("category")
        selected_providers = request.GET.getlist("provider")
        selected_rows = select_datasets(
            rows=rows, categories=selected_categories, providers=selected_providers
        )
        table = get_table_context(
            request=request,
            rows=table_rows(selected_rows),
            headers=list(AVAILABLE_DATASETS_HEADERS),
            caption="",
            table_url=(self.url or "") + self.reverse_subpage("available_datasets_table"),
            table_id="available-datasets",
        )

        return AvailableDatasetsTable(
            table=table,
            categories=sorted({row["Category"] for row in rows} - {""}),
            providers=sorted({row["Provider"] for row in rows} - {""}),
            selected_categories=selected_categories,
            selected_providers=selected_providers,
        )
