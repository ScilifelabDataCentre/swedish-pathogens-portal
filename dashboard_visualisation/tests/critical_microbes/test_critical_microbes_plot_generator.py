"""Tests for Critical Microbes figure generation."""

import io

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.plot_generator import generate_figures
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import build_source_zip


class TestGenerateFigures(SimpleTestCase):
    """Test the generate_figures function."""

    def test_returns_map_key_numbers_and_available_datasets(self) -> None:
        """All CSV files in the zip are used."""
        figures = generate_figures(io.BytesIO(build_source_zip()))
        self.assertEqual(
            set(figures),
            {
                "critical_microbes_request_status_map",
                "critical_microbes_key_numbers",
                "critical_microbes_available_datasets",
                "critical_microbes_dataset_categories",
                "critical_microbes_dataset_providers",
            },
        )

    def test_returns_key_numbers(self) -> None:
        """Regions per status in pipeline order, and the sample's datasets table summary.

        The sample has 5 datasets, 6 matched variables, 3 providers and 3 categories.
        """
        figures = generate_figures(io.BytesIO(build_source_zip()))

        self.assertEqual(
            figures["critical_microbes_key_numbers"],
            {
                "regions": [
                    {"label": "Communication planned", "count": 7},
                    {"label": "Under review", "count": 11},
                    {"label": "Data delivery in progress", "count": 2},
                    {"label": "Data available", "count": 1},
                ],
                "datasets": [
                    {"label": "Datasets", "count": 5},
                    {"label": "Variables", "count": 6},
                    {"label": "Providers", "count": 3},
                    {"label": "Categories", "count": 3},
                ],
            },
        )
