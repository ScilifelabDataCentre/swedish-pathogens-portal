"""Tests for the Critical Microbes service functions."""

import io
from types import SimpleNamespace

from django.test import RequestFactory, SimpleTestCase

from cms.services.critical_microbes import (
    _select_datasets,
    _table_rows,
    available_datasets_context,
)
from dashboard_visualisation.critical_microbes.available_datasets import read_available_datasets
from dashboard_visualisation.critical_microbes.constants import AVAILABLE_DATASETS_HEADERS
from dashboard_visualisation.critical_microbes.plot_generator import generate_figures
from dashboard_visualisation.tests.fixtures.critical_microbes.utils import (
    FIXTURES_DIR,
    build_source_zip,
)

SAMPLE_CSV = FIXTURES_DIR / "available_datasets.csv"
VARIABLES_CSV = FIXTURES_DIR / "variables.csv"


class TestAvailableDatasetsContext(SimpleTestCase):
    """Test the available_datasets_context function."""

    def setUp(self) -> None:
        """Wrap the data generated from the sample zip like a DashboardData upload."""
        data = generate_figures(io.BytesIO(build_source_zip()))
        self.dashboard_data = SimpleNamespace(data=data)

    def test_every_box_is_ticked_on_first_load(self) -> None:
        """Without filter values in the request, all boxes are ticked and all rows shown."""
        context = available_datasets_context(
            request=RequestFactory().get("/"),
            dashboard_data=self.dashboard_data,
            table_url="/datasets/",
        )

        self.assertEqual(context.selected_categories, context.categories)
        self.assertEqual(context.selected_providers, context.providers)
        self.assertEqual(context.table["total_count"], 5)

    def test_only_the_sent_boxes_are_ticked(self) -> None:
        """With filter values in the request, only those boxes are ticked."""
        context = available_datasets_context(
            request=RequestFactory().get("/", {"provider": "Provider A"}),
            dashboard_data=self.dashboard_data,
            table_url="/datasets/",
        )

        self.assertEqual(context.selected_categories, context.categories)
        self.assertEqual(context.selected_providers, ["Provider A"])
        self.assertEqual(context.table["total_count"], 2)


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
