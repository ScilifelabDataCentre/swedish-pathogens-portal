"""Tests for the Critical Microbes upload validator."""

import io

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.validators import validate_source_file
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import (
    FIXTURES_DIR,
    build_source_zip,
    build_zip,
)


class TestValidateSourceFile(SimpleTestCase):
    """Test the validate_source_file function."""

    def setUp(self) -> None:
        """Read the fixture CSV files."""
        self.region_status = (FIXTURES_DIR / "region_status.csv").read_bytes()
        self.available_datasets = (FIXTURES_DIR / "available_datasets.csv").read_bytes()
        self.variables = (FIXTURES_DIR / "variables.csv").read_bytes()

    def test_accepts_zip_with_all_files(self) -> None:
        """A zip holding all CSV files, with their columns, passes."""
        self.assertIsNone(validate_source_file(io.BytesIO(build_source_zip())))

    def test_rejects_upload_that_is_not_a_zip(self) -> None:
        """A CSV uploaded on its own is rejected, naming the files the zip needs."""
        result = validate_source_file(io.BytesIO(self.region_status))

        self.assertEqual(
            result,
            "An error occurred while reading your zip file: File is not a zip file "
            "Upload a .zip file containing the following files: "
            "region_status.csv, available_datasets.csv, variables.csv.",
        )

    def test_reports_missing_file(self) -> None:
        """A zip without one of the files is rejected."""
        upload = build_zip({"region_status.csv": self.region_status})
        result = validate_source_file(io.BytesIO(upload))

        self.assertEqual(result, "The zip is missing the file: 'available_datasets.csv'.")

    def test_reports_missing_columns(self) -> None:
        """Missing columns are reported with the file they are missing from."""
        upload = build_zip(
            {
                "region_status.csv": b"region,status\nUppsala,Levererat\n",
                "available_datasets.csv": self.available_datasets,
                "variables.csv": self.variables,
            }
        )
        result = validate_source_file(io.BytesIO(upload))

        self.assertEqual(result, "region_status.csv is missing the following columns: status_date")
