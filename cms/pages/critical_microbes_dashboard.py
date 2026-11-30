"""Wagtail page for the CRITICAL Microbes dashboard."""

from wagtail.admin.panels import FieldPanel
from wagtail.blocks import RichTextBlock, StaticBlock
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


class CriticalMicrobesDashboardPage(DashboardPage):
    """Wagtail page for the CRITICAL Microbes dashboard.

    Sub-classed from DashboardPage to inherit the card fields, keywords, related topics and
    the dashboard data. It has its own 'critical_microbes_content' StreamField, which adds
    the CRITICAL Microbes key numbers to the standard dashboard blocks. The 'content' field
    from the parent class is not used.

    Attributes:
        critical_microbes_content (StreamField): Main content of the page: text, figures,
            alerts, and the key numbers computed from the uploaded region status CSV.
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
        ],
        blank=False,
        block_counts={"key_numbers": {"max_num": 1}},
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
