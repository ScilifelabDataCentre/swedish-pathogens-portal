"""Tests for the CriticalMicrobesDashboardPage model."""

from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from wagtail.models import Page, Site
from wagtail.test.utils import WagtailPageTestCase

from cms.pages.critical_microbes_dashboard import CriticalMicrobesDashboardPage
from cms.pages.dashboard import DashboardPage
from cms.pages.dashboard_index import DashboardIndexPage
from cms.pages.home import HomePage
from cms.snippets.dashboard_data import DashboardData
from cms.tests.utils import create_test_image

SAMPLE_CSV = (
    Path(settings.BASE_DIR)
    / "dashboard_visualisation"
    / "tests"
    / "fixtures"
    / "critical_microbes"
    / "region_status.csv"
)


class TestCriticalMicrobesDashboardPage(WagtailPageTestCase):
    """Tests for the CriticalMicrobesDashboardPage model."""

    @classmethod
    def setUpTestData(cls) -> None:
        """Create a site with a home page, a dashboard index and the dashboard page."""
        root = Page.get_first_root_node()
        for child in root.get_children():
            child.delete()
        root = Page.get_first_root_node()
        cls.home = HomePage(title="Home", slug="home")
        root.add_child(instance=cls.home)

        Site.objects.update_or_create(
            is_default_site=True, defaults={"hostname": "testserver", "root_page": cls.home}
        )

        cls.index = DashboardIndexPage(title="Dashboards", slug="dashboards")
        cls.home.add_child(instance=cls.index)
        cls.index.save_revision().publish()

        cls.image = create_test_image(title="Test image", file_name="test_image.jpg")
        cls.page = CriticalMicrobesDashboardPage(
            title="Critical Microbes",
            slug="critical-microbes",
            description="Critical Microbes description",
            image=cls.image,
            data_status="active",
            critical_microbes_content=[("key_numbers", None)],
        )
        cls.index.add_child(instance=cls.page)
        cls.page.save_revision().publish()

    def test_content_panel_replaces_parent_content(self) -> None:
        """The panel dropped from the parent is its content field, replaced by our own."""
        self.assertEqual(DashboardPage.content_panels[-1].field_name, "content")
        self.assertEqual(
            CriticalMicrobesDashboardPage.content_panels[-1].field_name,
            "critical_microbes_content",
        )

    def test_renders_key_numbers_counted_from_upload(self) -> None:
        """Uploading the region status CSV counts the regions and shows them as tiles."""
        DashboardData.objects.create(
            dashboard_slug="critical-microbes",
            source_file=SimpleUploadedFile(
                "region_status.csv", SAMPLE_CSV.read_bytes(), "text/csv"
            ),
        )
        response = self.client.get(self.page.url)

        self.assertContains(response, "Under review")
        self.assertContains(response, ">11<")
        self.assertContains(response, "Data available")

        self.assertNotContains(response, "Key numbers are currently unavailable.")

    def test_renders_message_without_key_numbers(self) -> None:
        """Without uploaded key numbers, a short message is shown instead."""
        response = self.client.get(self.page.url)
        self.assertContains(response, "Key numbers are currently unavailable.")
