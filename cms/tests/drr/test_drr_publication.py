"""Tests for the DRR per-screen compound basis: which compounds a page publishes (C-Q34)."""

from __future__ import annotations

import polars as pl
from django.test import SimpleTestCase

from dashboard_visualisation.drr.loader import FeatureTable
from dashboard_visualisation.drr.publication import (
    COMPOUND_BASES,
    PUBLISHED_DATA_BASIS,
    compound_basis,
    compound_basis_report,
    compound_basis_token,
    exclude_compounds,
    unpublished_compounds,
)

SLUG = "sars-cov2-a549-ace2-validation"

# One row per well: (cbkid, pert_type, dose). CBK1 is scored at its measured
# dose; CBK2 is in the authors' input and unscored, as nirmatrelvir is; CBK3 is in
# neither; CBK4's name is in Table S8, but only at a dose it was never measured
# at; CBK5 is in neither and also carries a control row, as CBK281357 does in the
# real table; CTRL holds only control rows.
WELLS: list[tuple[str, str, float]] = [
    ("CBK1", "trt", 10.0),
    ("CBK1", "trt", 10.0),
    ("CBK2", "trt", 10.0),
    ("CBK3", "trt", 10.0),
    ("CBK3", "trt", 3.333333),
    ("CBK4", "trt", 10.0),
    ("CBK5", "trt", 10.0),
    ("CBK5", "negcon", 0.0),
    ("CTRL", "negcon", 0.0),
    ("CTRL", "non-inf", 0.0),
]


def _table(wells: list[tuple[str, str, float]] = WELLS) -> FeatureTable:
    """Build a minimal feature table with one row per well."""
    frame = pl.DataFrame(
        {
            "Metadata_Barcode": ["P1"] * len(wells),
            "cbkid": [cbkid for cbkid, _, _ in wells],
            "pert_type": [pert_type for _, pert_type, _ in wells],
            "cmpd_conc": [dose for _, _, dose in wells],
            "AreaShape_Area_nuclei": [float(index) for index in range(len(wells))],
        }
    )
    return FeatureTable(
        frame=frame,
        metadata_columns=["Metadata_Barcode", "cbkid", "pert_type", "cmpd_conc"],
        feature_columns=["AreaShape_Area_nuclei"],
    )


def _index() -> pl.DataFrame:
    """Build the compound index the table's names are matched through."""
    return pl.DataFrame(
        {
            "cbkid": ["CBK1", "CBK2", "CBK3", "CBK4", "CBK5", "CTRL"],
            "name": ["alpha", None, "gamma", "delta", "epsilon", None],
            "pert_iname": [None, "nirmatrelvir", None, None, None, None],
        },
        schema={"cbkid": pl.String, "name": pl.String, "pert_iname": pl.String},
    )


def _s8() -> pl.DataFrame:
    """Build Table S8 as ``load_table_s8`` returns it: alpha at 10 µM, delta at 0.3 µM only."""
    return pl.DataFrame(
        {
            "compound_name": ["alpha", "alpha", "delta"],
            "dose_um": [10.0, 0.3, 0.3],
            "morphology_score": [0.8, 0.1, 0.9],
            "cell_count_pct": [100.0, 104.0, 90.0],
            "infection_rate_pct": [20.0, 95.0, 10.0],
        }
    )


def _names(*, empty: bool = False) -> pl.DataFrame:
    """Build the authors' input as ``load_compound_names`` returns it: unreduced rows."""
    rows = (
        []
        if empty
        else [
            ("CBK2", "nirmatrelvir", "trt"),
            ("CBK2", "nirmatrelvir", "trt"),
            ("CTRL", "DMSO", "negcon"),
        ]
    )
    return pl.DataFrame(
        rows,
        schema={"cbkid": pl.String, "pert_iname": pl.String, "pert_type": pl.String},
        orient="row",
    )


class CompoundBasisRegistryTests(SimpleTestCase):
    """The registry answers per screen, and refuses a screen it does not know."""

    def test_the_validation_screen_publishes_the_papers_compounds(self) -> None:
        """A549-ACE2 keeps what Table S8 scores or the authors' input holds."""
        self.assertEqual(compound_basis(SLUG), PUBLISHED_DATA_BASIS)

    def test_an_unregistered_slug_raises(self) -> None:
        """No default: a new screen must declare its own basis, even "no rule"."""
        with self.assertRaisesMessage(ValueError, "no-such-screen"):
            compound_basis("no-such-screen")

    def test_every_registered_basis_is_known_or_none(self) -> None:
        """A basis the code does not implement would publish everything under its name."""
        for slug, basis in COMPOUND_BASES.items():
            self.assertIn(basis, (PUBLISHED_DATA_BASIS, None), slug)


class UnpublishedCompoundsTests(SimpleTestCase):
    """The rule: a treated compound stays if S8 scores it or the authors' input holds it."""

    def setUp(self) -> None:
        """Apply the rule to the fixture."""
        self.unpublished = unpublished_compounds(_table(), _index(), _s8(), _names())

    def test_a_scored_compound_stays(self) -> None:
        """CBK1 has a Table S8 score at its measured dose."""
        self.assertNotIn("CBK1", self.unpublished)

    def test_an_unscored_compound_in_the_authors_input_stays(self) -> None:
        """CBK2 has no score but is in the published input, as nirmatrelvir and GC376 are."""
        self.assertNotIn("CBK2", self.unpublished)

    def test_a_compound_in_neither_is_removed(self) -> None:
        """CBK3 is neither scored nor in the input."""
        self.assertIn("CBK3", self.unpublished)

    def test_a_name_without_its_dose_is_not_a_score(self) -> None:
        """CBK4's name is in S8, but the name-and-dose join gives it no score."""
        self.assertIn("CBK4", self.unpublished)

    def test_a_control_only_id_is_never_listed(self) -> None:
        """CTRL has no treated well, so the rule does not apply to it."""
        self.assertNotIn("CTRL", self.unpublished)

    def test_the_result_is_exactly_the_out_of_set_treated_ids_sorted(self) -> None:
        """Nothing else is removed, and the order does not depend on the input's."""
        self.assertEqual(self.unpublished, ["CBK3", "CBK4", "CBK5"])

    def test_without_any_input_row_every_unscored_compound_goes(self) -> None:
        """An empty input leaves only the scored compound."""
        self.assertEqual(
            unpublished_compounds(_table(), _index(), _s8(), _names(empty=True)),
            ["CBK2", "CBK3", "CBK4", "CBK5"],
        )


class ExcludeCompoundsTests(SimpleTestCase):
    """The cut drops the treated wells of the listed compounds and nothing else."""

    def test_drops_exactly_the_treated_wells_of_the_listed_ids(self) -> None:
        """CBK3's two wells and CBK5's treated well go; every other row stays, in order."""
        table = _table()

        cut, n_removed = exclude_compounds(table, ["CBK3", "CBK5"])

        self.assertEqual(n_removed, 3)
        self.assertEqual(
            list(zip(cut.frame["cbkid"], cut.frame["pert_type"], strict=True)),
            [
                ("CBK1", "trt"),
                ("CBK1", "trt"),
                ("CBK2", "trt"),
                ("CBK4", "trt"),
                ("CBK5", "negcon"),
                ("CTRL", "negcon"),
                ("CTRL", "non-inf"),
            ],
        )
        self.assertEqual(cut.feature_columns, table.feature_columns)
        self.assertEqual(cut.metadata_columns, table.metadata_columns)

    def test_no_control_row_is_removed(self) -> None:
        """Naming a control id removes none of its rows: controls are never cut."""
        table = _table()

        cut, n_removed = exclude_compounds(table, ["CTRL", "CBK5"])

        controls = pl.col("pert_type") != "trt"
        self.assertEqual(n_removed, 1)
        self.assertTrue(cut.frame.filter(controls).equals(table.frame.filter(controls)))

    def test_an_empty_list_keeps_every_row(self) -> None:
        """Nothing to remove is a valid outcome."""
        table = _table()

        cut, n_removed = exclude_compounds(table, [])

        self.assertEqual(n_removed, 0)
        self.assertTrue(cut.frame.equals(table.frame))


class CompoundBasisTokenTests(SimpleTestCase):
    """The digest token names the basis and the ids it removed."""

    def test_the_token_is_the_basis_and_the_sorted_ids(self) -> None:
        """Order does not reach the token."""
        self.assertEqual(
            compound_basis_token(PUBLISHED_DATA_BASIS, ["CBK3", "CBK1"]),
            f"compound-basis:{PUBLISHED_DATA_BASIS}:CBK1,CBK3",
        )
        self.assertEqual(
            compound_basis_token(PUBLISHED_DATA_BASIS, ["CBK1", "CBK3", "CBK1"]),
            compound_basis_token(PUBLISHED_DATA_BASIS, ["CBK3", "CBK1"]),
        )

    def test_the_token_is_present_when_nothing_is_removed(self) -> None:
        """A basis that removes nothing is still a basis of its own."""
        self.assertEqual(
            compound_basis_token(PUBLISHED_DATA_BASIS, []),
            f"compound-basis:{PUBLISHED_DATA_BASIS}:",
        )

    def test_no_rule_is_a_token_distinct_from_any_rule(self) -> None:
        """A screen without the rule is told apart from one whose rule removed nothing."""
        self.assertEqual(compound_basis_token(None, []), "compound-basis::")
        self.assertNotEqual(
            compound_basis_token(None, []), compound_basis_token(PUBLISHED_DATA_BASIS, [])
        )


class CompoundBasisReportTests(SimpleTestCase):
    """``summary.json`` counts what the basis removed and never names it."""

    def test_the_report_counts_compounds_and_rows(self) -> None:
        """Three compounds over four wells, under the basis's name."""
        self.assertEqual(
            compound_basis_report(
                basis=PUBLISHED_DATA_BASIS,
                unpublished=["CBK3", "CBK4", "CBK5"],
                n_rows_excluded=4,
            ),
            {
                "basis": PUBLISHED_DATA_BASIS,
                "n_compounds_excluded": 3,
                "n_rows_excluded": 4,
            },
        )

    def test_the_report_names_no_id(self) -> None:
        """The removed ids reach the digests only, as the excluded plate stems do."""
        report = compound_basis_report(
            basis=PUBLISHED_DATA_BASIS, unpublished=["CBK3"], n_rows_excluded=2
        )

        self.assertNotIn("CBK3", repr(report))

    def test_no_rule_reports_nothing_removed(self) -> None:
        """A screen without the rule records that, with zero counts."""
        self.assertEqual(
            compound_basis_report(basis=None, unpublished=[], n_rows_excluded=0),
            {"basis": None, "n_compounds_excluded": 0, "n_rows_excluded": 0},
        )
