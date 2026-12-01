"""Tests for Critical Microbes figure generation."""

import io

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.plot_generator import (
    generate_figures,
    get_critical_microbes_key_numbers,
)
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import (
    FIXTURES_DIR,
    build_source_zip,
)
from dashboard_visualisation.utils.uploads import read_csv_dataframe


class TestGenerateFigures(SimpleTestCase):
    """Test the generate_figures function."""

    def test_returns_map_key_numbers_and_available_datasets(self) -> None:
        """Both CSV files in the zip are used."""
        figures = generate_figures(io.BytesIO(build_source_zip()))
        self.assertEqual(
            set(figures),
            {
                "critical_microbes_request_status_map",
                "critical_microbes_key_numbers",
                "critical_microbes_available_datasets",
            },
        )


class TestGetCriticalMicrobesKeyNumbers(SimpleTestCase):
    """Test the get_critical_microbes_key_numbers function."""

    def test_counts_regions_per_status_in_pipeline_order(self) -> None:
        """One count per status, from the sample file."""
        data = read_csv_dataframe(FIXTURES_DIR / "region_status.csv")
        key_numbers = get_critical_microbes_key_numbers(data)

        self.assertEqual(
            key_numbers,
            [
                {"status": "Communication planned", "count": 7},
                {"status": "Under review", "count": 11},
                {"status": "Data delivery in progress", "count": 2},
                {"status": "Data available", "count": 1},
            ],
        )
