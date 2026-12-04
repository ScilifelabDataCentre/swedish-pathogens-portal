"""Wagtail page for the Critical Microbes dashboard tabs."""

from datetime import date
from typing import TYPE_CHECKING, Any

from django.db import models
from django.http import HttpRequest
from django.utils.functional import cached_property
from wagtail.admin.panels import FieldPanel
from wagtail.blocks import RichTextBlock, StaticBlock
from wagtail.fields import StreamField
from wagtail.models import Page
from wagtail.search import index

from cms.blocks import AlertBlock, CollapsibleBlock, StaticFigureBlock
from cms.pages.critical_microbes_dashboard import CriticalMicrobesDashboardPage
from cms.services.critical_microbes import available_datasets_context

if TYPE_CHECKING:
    from cms.snippets.dashboard_data import DashboardData


class CriticalMicrobesDashboardSubPage(Page):
    """A tab of the Critical Microbes dashboard, e.g. "Methodology" or "FAQs".

    A child page of CriticalMicrobesDashboardPage, which is the "Overview" tab. The page title is
    the tab label. The dashboard heading, status, "Data last updated" and tabs come from
    the parent.

    Attributes:
        navigation_order (int): Position of the tab, after "Overview". Lower numbers first.
        critical_microbes_content (StreamField): Main content of the tab: text, alerts,
            collapsibles, images and the available datasets table.
    """

    template = "cms/pages/critical_microbes/critical_microbes_dashboard.html"
    parent_page_types = ["cms.CriticalMicrobesDashboardPage"]
    subpage_types = []

    navigation_order = models.PositiveIntegerField(default=1)

    critical_microbes_content = StreamField(
        [
            ("text", RichTextBlock()),
            ("alert", AlertBlock()),
            ("collapsible", CollapsibleBlock()),
            ("static_figure", StaticFigureBlock()),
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
        block_counts={"available_datasets": {"max_num": 1}},
    )

    search_fields = Page.search_fields + [
        index.SearchField("critical_microbes_content"),
        index.AutocompleteField("critical_microbes_content"),
    ]

    content_panels = Page.content_panels + [
        FieldPanel(
            "navigation_order",
            help_text="Position of this tab, after Overview. Lower numbers appear first.",
        ),
        FieldPanel(
            "critical_microbes_content",
            help_text="Main content: text, alerts, collapsibles, images and the datasets table.",
        ),
    ]

    class Meta:
        """Meta options for the CriticalMicrobesDashboardSubPage model."""

        verbose_name = "Critical Microbes Dashboard Tab"

    @cached_property
    def parent(self) -> CriticalMicrobesDashboardPage:
        """Return the dashboard page this tab belongs to."""
        return self.get_parent().specific

    @cached_property
    def dashboard_data(self) -> DashboardData | None:
        """Return the parent's dashboard data.

        We defer loading the JSON as most tabs only need the "Data last updated" date.
        So we only load when actually needed, e.g. by the available datasets table.
        """
        # Imported here to avoid a circular import.
        from cms.snippets.dashboard_data import DashboardData

        return DashboardData.objects.defer("data").filter(dashboard_slug=self.parent.slug).first()

    @property
    def dashboard_data_updated_at(self) -> date | None:
        """Return the "Data last updated" date, falling back to the parent's."""
        data_date = getattr(self.dashboard_data, "data_updated_at", None)
        return data_date or self.parent.dashboard_data_updated_at

    def get_data_status_display(self) -> str:
        """Return the parent's data status label."""
        return self.parent.get_data_status_display()

    @property
    def navigation_tabs(self) -> list[dict[str, str]]:
        """Return the parent's tabs."""
        return self.parent.navigation_tabs

    def get_context(self, request: HttpRequest) -> dict[str, Any]:
        """Show the dashboard's heading and title, and add the table if this tab has it."""
        # Imported here to avoid a circular import.
        from cms.pages.dashboard_index import DashboardIndexPage

        context = super().get_context(request)
        heading_page = self.get_ancestors().type(DashboardIndexPage).first()
        context["page_heading"] = heading_page.title if heading_page else ""
        context["page_title"] = self.parent.title
        if any(
            block.block_type == "available_datasets" for block in self.critical_microbes_content
        ):
            context["available_datasets"] = available_datasets_context(
                request=request,
                dashboard_data=self.dashboard_data,
                table_url=self.parent.available_datasets_table_url,
            )
        return context
