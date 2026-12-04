"""Tests for the Critical Microbes available datasets table."""

from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.available_datasets import (
    read_available_datasets,
    select_datasets,
    table_rows,
)
from dashboard_visualisation.critical_microbes.constants import (
    AVAILABLE_DATASETS_COLUMNS,
    AVAILABLE_DATASETS_HEADERS,
)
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


class TestSelectDatasets(SimpleTestCase):
    """Test the select_datasets function."""

    def test_filters_by_categories_and_providers(self) -> None:
        """Each filter, several ticked values, both together, and nothing ticked."""
        rows = read_available_datasets(datasets_file=SAMPLE_CSV, variables_file=VARIABLES_CSV)
        cases = {
            "category": (["Category 1"], [], ["Example register A", "Example register B"]),
            "provider": ([], ["Provider A"], ["Example register A", "Example register C"]),
            "two categories": (
                ["Category 1", "Category 3"],
                [],
                ["Example register A", "Example register B", "Example register E"],
            ),
            "both": (["Category 2"], ["Provider A"], ["Example register C"]),
            "nothing ticked": ([], [], [f"Example register {letter}" for letter in "ABCDE"]),
        }
        for name, (categories, providers, expected) in cases.items():
            with self.subTest(name):
                selected = select_datasets(rows=rows, categories=categories, providers=providers)
                self.assertEqual([row["Dataset / register"] for row in selected], expected)


class TestTableRows(SimpleTestCase):
    """Test the table_rows function."""

    def setUp(self) -> None:
        """Build the variables cell of each sample dataset."""
        rows = read_available_datasets(datasets_file=SAMPLE_CSV, variables_file=VARIABLES_CSV)
        column = AVAILABLE_DATASETS_HEADERS.index("Variables")
        self.cells = [row_cells[column] for row_cells in table_rows(rows)]

    def test_variables_cell_opens_modal_listing_them(self) -> None:
        """The variable count button is followed by a modal with the dataset's variables."""
        self.assertIn(
            'aria-label="Show the 2 variables of Example register A">2</button>',
            self.cells[0],
        )
        self.assertIn('<dialog class="modal">', self.cells[0])
        self.assertIn("<td>example_date</td><td>DATE</td>", self.cells[0])

    def test_variables_are_escaped(self) -> None:
        """Markup in the CSV is shown as text."""
        self.assertIn("with &lt;b&gt;markup&lt;/b&gt;", self.cells[1])

    def test_dataset_without_variables_shows_n_a(self) -> None:
        """No button or modal when a dataset has no variables."""
        self.assertEqual(self.cells[3].strip(), "N/A")
