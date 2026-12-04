"""Tests for the Critical Microbes service functions."""

from django.test import SimpleTestCase

from cms.services.critical_microbes import _select_datasets, _table_rows
from dashboard_visualisation.critical_microbes.available_datasets import read_available_datasets
from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_HEADERS
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import FIXTURES_DIR

SAMPLE_CSV = FIXTURES_DIR / "available_datasets.csv"
VARIABLES_CSV = FIXTURES_DIR / "variables.csv"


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
                selected = _select_datasets(rows=rows, categories=categories, providers=providers)
                self.assertEqual([row["Dataset / register"] for row in selected], expected)


class TestTableRows(SimpleTestCase):
    """Test the table_rows function."""

    def setUp(self) -> None:
        """Build the variables cell of each sample dataset."""
        rows = read_available_datasets(datasets_file=SAMPLE_CSV, variables_file=VARIABLES_CSV)
        column = AVAILABLE_DATASETS_HEADERS.index("Variables")
        self.cells = [row_cells[column] for row_cells in _table_rows(rows)]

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
