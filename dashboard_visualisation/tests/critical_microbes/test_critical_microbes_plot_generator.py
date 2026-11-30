"""Tests for CRITICAL Microbes figure generation."""

from pathlib import Path

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.plot_generator import (
    generate_figures,
    get_critical_microbes_key_numbers,
)
from dashboard_visualisation.utils.uploads import read_csv_dataframe

SAMPLE_CSV = (
    Path(__file__).resolve().parent.parent / "fixtures" / "critical_microbes" / "region_status.csv"
)


class TestGenerateFigures(SimpleTestCase):
    """Test the generate_figures function."""

    def test_returns_map_and_key_numbers(self) -> None:
        """The region status map and the key numbers are produced."""
        figures = generate_figures(SAMPLE_CSV)
        self.assertEqual(
            set(figures), {"critical_microbes_request_status_map", "critical_microbes_key_numbers"}
        )


class TestGetCriticalMicrobesKeyNumbers(SimpleTestCase):
    """Test the get_critical_microbes_key_numbers function."""

    def test_counts_regions_per_status_in_pipeline_order(self) -> None:
        """One count per status, from the sample file."""
        key_numbers = get_critical_microbes_key_numbers(read_csv_dataframe(SAMPLE_CSV))

        self.assertEqual(
            key_numbers,
            [
                {"status": "Communication planned", "count": 7},
                {"status": "Under review", "count": 11},
                {"status": "Data delivery in progress", "count": 2},
                {"status": "Data available", "count": 1},
            ],
        )
