"""Tests for reading the Critical Microbes available datasets and variables files."""

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.available_datasets import read_available_datasets
from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_COLUMNS
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import FIXTURES_DIR

SAMPLE_CSV = FIXTURES_DIR / "available_datasets.csv"
VARIABLES_CSV = FIXTURES_DIR / "variables.csv"


class TestReadAvailableDatasets(SimpleTestCase):
    """Test the read_available_datasets function."""

    def setUp(self) -> None:
        """Read the sample datasets and variables files."""
        self.rows = read_available_datasets(datasets_file=SAMPLE_CSV, variables_file=VARIABLES_CSV)

    def test_reads_only_the_table_columns_needed(self) -> None:
        """Other columns in the sheet (e.g. the numb of 'Variables') are ignored."""
        self.assertEqual(list(self.rows[0]), [*AVAILABLE_DATASETS_COLUMNS, "Variables"])

    def test_variables_are_attached_to_their_dataset(self) -> None:
        """Each dataset gets its rows from variables.csv; a dataset without any gets none."""
        self.assertEqual([len(row["Variables"]) for row in self.rows], [2, 3, 1, 0, 0])
        self.assertEqual(
            self.rows[0]["Variables"][1],
            {
                "name": "example_date",
                "data_type": "DATE",
                "description": "Invented date for register A.",
            },
        )

    def test_year_coverage_is_formatted(self) -> None:
        """Year coverage is shown with consistent spacing; a blank entry stays blank."""
        self.assertEqual(
            [row["Year coverage"] for row in self.rows],
            ["1997, 1998-2001, 2003-2007", "2010", "", "2015-2020", "2018"],
        )
