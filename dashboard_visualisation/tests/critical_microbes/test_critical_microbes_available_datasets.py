"""Tests for the Critical Microbes available datasets table."""

import io

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.available_datasets import (
    read_available_datasets,
    select_datasets,
)
from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_COLUMNS
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import FIXTURES_DIR

SAMPLE_CSV = FIXTURES_DIR / "available_datasets.csv"


class TestReadAvailableDatasets(SimpleTestCase):
    """Test the read_available_datasets function."""

    def setUp(self) -> None:
        """Read the sample file."""
        self.rows = read_available_datasets(SAMPLE_CSV)

    def test_reads_only_the_table_columns_needed(self) -> None:
        """Other columns in the sheet (the fixture has 'Short name') are ignored."""
        self.assertEqual(list(self.rows[0]), list(AVAILABLE_DATASETS_COLUMNS))

    def test_year_coverage_is_formatted(self) -> None:
        """Year coverage is shown with consistent spacing; a blank entry stays blank."""
        self.assertEqual(
            [row["Year coverage"] for row in self.rows],
            ["1997, 1998-2001, 2003-2007", "2010", "", "2015-2020", "2018"],
        )

    def test_documentation_links_use_https(self) -> None:
        """An https link is kept, http is upgraded, and a missing scheme gets https://."""
        self.assertEqual(
            [row["Documentation"] for row in self.rows],
            [
                "https://example.org/register-a",
                "https://example.org/register-b",
                "https://example.org/register-c",
                "https://www.example.org/register-d",
                "https://example.org/register-e",
            ],
        )

    def test_javascript_link_is_dropped(self) -> None:
        """A javascript: link is not a valid https address, so no link is shown."""
        csv = (
            "Dataset / register,Provider,Category,What it contains,Potential study use,"
            "Year coverage,Variables,Documentation\n"
            ",,,,,,,javascript:alert(1)\n"
        )
        with self.assertLogs(
            "dashboard_visualisation.critical_microbes.available_datasets", level="WARNING"
        ) as logs:
            rows = read_available_datasets(io.BytesIO(csv.encode()))
        self.assertEqual(rows[0]["Documentation"], "")
        self.assertIn("javascript:alert(1)", logs.output[0])


class TestSelectDatasets(SimpleTestCase):
    """Test the select_datasets function."""

    def test_filters_by_category_and_provider(self) -> None:
        """Each filter, and both together."""
        rows = read_available_datasets(SAMPLE_CSV)
        cases = {
            "category": ({"category": "Category 1"}, ["Example register A", "Example register B"]),
            "provider": ({"provider": "Provider A"}, ["Example register A", "Example register C"]),
            "both": ({"category": "Category 2", "provider": "Provider A"}, ["Example register C"]),
        }
        for name, (params, expected) in cases.items():
            with self.subTest(name):
                selected = select_datasets(rows, params)
                self.assertEqual([row["Dataset / register"] for row in selected], expected)
