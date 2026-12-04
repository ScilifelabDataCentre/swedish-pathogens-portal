"""Tests for the CriticalMicrobesDashboardPage model."""

from django.core.files.uploadedfile import SimpleUploadedFile
from wagtail.models import Page, Site
from wagtail.test.utils import WagtailPageTestCase

from cms.pages.critical_microbes_dashboard import CriticalMicrobesDashboardPage
from cms.pages.dashboard import DashboardPage
from cms.pages.dashboard_index import DashboardIndexPage
from cms.pages.home import HomePage
from cms.snippets.dashboard_data import DashboardData
from cms.tests.utils import create_test_image
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import build_source_zip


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
            critical_microbes_content=[("key_numbers", None), ("available_datasets", None)],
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

    def _upload_source_zip(self) -> None:
        DashboardData.objects.create(
            dashboard_slug="critical-microbes",
            source_file=SimpleUploadedFile(
                "critical_microbes.zip", build_source_zip(), "application/zip"
            ),
        )

    def test_renders_key_numbers_counted_from_upload(self) -> None:
        """Uploading the zip counts the regions in region_status.csv and shows them as tiles."""
        self._upload_source_zip()

        response = self.client.get(self.page.url)

        self.assertContains(response, "Under review")
        self.assertContains(response, ">11<")
        self.assertContains(response, "Data available")

        self.assertNotContains(response, "Key numbers are currently unavailable.")

    def test_renders_available_datasets_from_upload(self) -> None:
        """Uploading the zip shows available_datasets.csv as a table with filters."""
        self._upload_source_zip()

        response = self.client.get(self.page.url)

        self.assertContains(response, "Example register A")
        self.assertContains(response, 'name="provider" value="Provider C"')
        self.assertContains(response, "<td>example_date</td>")
        self.assertNotContains(response, "Available datasets are currently unavailable.")

    def test_search_matches_variables(self) -> None:
        """Searching a variable name keeps only the datasets holding it."""
        self._upload_source_zip()
        url = self.page.url + self.page.reverse_subpage("available_datasets_table")

        response = self.client.get(path=url, data={"search": "example_date"})

        self.assertContains(response, "Example register A")
        self.assertNotContains(response, "Example register B")

    def test_renders_messages_without_upload(self) -> None:
        """Without an upload, short messages are shown instead of the key numbers and table."""
        response = self.client.get(self.page.url)

        self.assertContains(response, "Key numbers are currently unavailable.")
        self.assertContains(response, "Available datasets are currently unavailable.")
