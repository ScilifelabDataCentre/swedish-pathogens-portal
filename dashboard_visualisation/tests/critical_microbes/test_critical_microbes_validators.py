"""Tests for the CRITICAL Microbes column validator."""

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.constants import REQUIRED_COLUMNS
from dashboard_visualisation.critical_microbes.validators import validate_source_columns


class TestValidateSourceColumns(SimpleTestCase):
    """Test the validate_source_columns function."""

    def test_returns_none_when_all_expected_columns_are_present(self) -> None:
        """All required columns present passes."""
        self.assertIsNone(validate_source_columns(list(REQUIRED_COLUMNS)))

    def test_returns_missing_column(self) -> None:
        """A single missing column is reported."""
        result = validate_source_columns(["region", "status"])

        self.assertEqual(result, "Missing columns: status_date")

    def test_returns_all_missing_columns(self) -> None:
        """All missing columns are reported, sorted."""
        result = validate_source_columns(["region"])

        self.assertEqual(result, "Missing columns: status, status_date")
