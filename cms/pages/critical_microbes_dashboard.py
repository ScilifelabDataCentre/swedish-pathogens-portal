"""Wagtail page for the Critical Microbes dashboard."""

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.functional import cached_property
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
from cms.services.critical_microbes import available_datasets_context


class CriticalMicrobesDashboardPage(RoutablePageMixin, DashboardPage):
    """Wagtail page for the Critical Microbes dashboard "Overview" tab.

    Sub-classed from DashboardPage to inherit the card fields, keywords, related topics and
    the dashboard data. It has its own 'critical_microbes_content' StreamField, which adds
    the Critical Microbes key numbers to the standard dashboard blocks. The 'content' field
    from the parent class is not used.

    The other tabs are CriticalMicrobesDashboardSubPage children. The available datasets
    table is shown on one of them, but its HTMX route stays on this page.

    Attributes:
        critical_microbes_content (StreamField): Main content of the page: text, figures,
            alerts and the key numbers for the regions and the datasets.
    """

    template = "cms/pages/critical_microbes/critical_microbes_dashboard.html"
    parent_page_types = ["cms.DashboardIndexPage"]
    subpage_types = ["cms.CriticalMicrobesDashboardSubPage"]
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
                "region_key_numbers",
                StaticBlock(
                    admin_text=(
                        "Shows the number of regions at each data request status, "
                        "counted from the uploaded region status CSV."
                    ),
                    template="cms/pages/critical_microbes/partials/region_key_numbers.html",
                ),
            ),
            (
                "dataset_key_numbers",
                StaticBlock(
                    admin_text=(
                        "Shows the number of datasets, variables, providers and categories, "
                        "counted from the uploaded available datasets and variables CSVs."
                    ),
                    template="cms/pages/critical_microbes/partials/dataset_key_numbers.html",
                ),
            ),
        ],
        blank=False,
        block_counts={"region_key_numbers": {"max_num": 1}, "dataset_key_numbers": {"max_num": 1}},
    )

    search_fields = DashboardPage.search_fields + [
        index.SearchField("critical_microbes_content"),
        index.AutocompleteField("critical_microbes_content"),
    ]

    # Replaces the parent's unused "content" field.
    content_panels = DashboardPage.content_panels[:-1] + [
        FieldPanel(
            "critical_microbes_content",
            help_text="Main content: text, key numbers, figures, and alerts.",
        ),
    ]

    class Meta:
        """Meta options for the CriticalMicrobesDashboardPage model."""

        verbose_name = "Critical Microbes Dashboard"

    @cached_property
    def navigation_tabs(self) -> list[dict[str, str]]:
        """Return the tabs: this page as "Overview", then the live subpages by navigation_order."""
        tabs = [{"title": "Overview", "url": self.url}]
        children = self.get_children().live().specific()
        for child in sorted(children, key=lambda child: (child.navigation_order, child.title)):
            tabs.append({"title": child.title, "url": child.url})
        return tabs

    @property
    def available_datasets_table_url(self) -> str:
        """Return the URL of the available datasets table route below."""
        return (self.url or "") + self.reverse_subpage("available_datasets_table")

    @path("datasets/", name="available_datasets_table")
    def available_datasets_table(self, request: HttpRequest) -> HttpResponse:
        """Serve the available datasets table content partial.

        Raises:
            Http404: If no available_datasets.csv has been uploaded.
        """
        available_datasets = available_datasets_context(
            request=request,
            dashboard_data=self.dashboard_data,
            table_url=self.available_datasets_table_url,
        )
        if available_datasets is None:
            raise Http404("No available datasets information has been uploaded")
        return render(
            request,
            "cms/components/data_table_content.html",
            {"t": available_datasets.table},
        )
