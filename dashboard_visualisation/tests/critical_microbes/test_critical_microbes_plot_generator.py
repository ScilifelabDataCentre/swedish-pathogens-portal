"""Tests for CRITICAL Microbes figure generation."""

from pathlib import Path

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.plot_generator import generate_figures
from dashboard_visualisation.registry import generate_figures as registry_generate_figures

SAMPLE_CSV = (
    Path(__file__).resolve().parent.parent / "fixtures" / "critical_microbes" / "region_status.csv"
)


class TestGenerateFigures(SimpleTestCase):
    """Test the generate_figures function."""

    def test_returns_only_the_map(self) -> None:
        """Only the region status map is produced."""
        figures = generate_figures(SAMPLE_CSV)
        self.assertEqual(set(figures), {"critical_microbes_request_status_map"})

    def test_registry_generates_map(self) -> None:
        """The registry dispatches the slug to this package."""
        figures = registry_generate_figures("critical-microbes", SAMPLE_CSV)
        self.assertEqual(set(figures), {"critical_microbes_request_status_map"})
