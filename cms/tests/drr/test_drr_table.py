"""Tests for the DRR compound table from the paper's Tables S8 and S9.

FREYA-3011, FREYA-3206, FREYA-2540's name-and-dose join and DIPL column, and
every-dose's row switch over ``doses.parquet``.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import polars as pl
from django.test import SimpleTestCase
from openpyxl import Workbook

from cms.tests.drr.test_drr_downloads import DrrDownloadRouteTestCase
from dashboard_visualisation.drr.compounds import compound_label
from dashboard_visualisation.drr.table import (
    HIT_THRESHOLD,
    NOT_REPORTED,
    SORT_OPTIONS,
    TABLE_COLUMNS,
    TABLE_HEADERS,
    build_compound_table,
    build_dose_table,
    filter_state,
    load_table_s8,
    load_table_s9,
    reduce_to_compounds,
    select_rows,
    table_rows,
    tested_doses,
    treated_ids,
)

# Table S8's own header row. The last two columns are its legend block, which the
# loader must ignore.
S8_HEADER = [
    "Compound_name",
    "Concentration (uM)",
    "morphology_score",
    "Cell count (%)",
    "Infection rate (%)",
    None,
    "Cell Painting (morphology score)",
]


def write_s8(path: Path, rows: list[tuple]) -> Path:
    """Write a Table S8-shaped workbook; doses are stored as text, as the sheet does."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(S8_HEADER)
    for name, dose, morphology, cell_count, infection in rows:
        sheet.append([name, str(dose), morphology, cell_count, infection, None, None])
    sheet["F2"] = "Threshold "
    sheet["G2"] = ">0.5 morphology score"
    workbook.save(path)
    return path


# Table S9's own header row on its %DIPL sheet, with the 48 h and 72 h readouts
# and the legend block the loader must ignore.
S9_HEADER = [
    "Compound_name",
    "concentration (uM)",
    "24h DIPL (%)",
    "24h cell count",
    "48h DIPL ( %)",
    "48h cell count",
    "72h DIPL( %)",
    "72h cell count",
    "Notes",
    "Cell line",
    "A549-ACE2",
]


def write_s9(path: Path, rows: list[tuple], header: list[str] | None = None) -> Path:
    """Write a Table S9-shaped workbook whose %DIPL sheet is not the first.

    Each row is ``(name, dose, dipl_24h)``; doses and values are stored as text.
    """
    workbook = Workbook()
    workbook.active.title = "dose_response_24h"
    workbook.active.append(["Compound_name", "IC50_nM", "slope", "curve"])
    sheet = workbook.create_sheet("%DIPL")
    sheet.append(header or S9_HEADER)
    for name, dose, dipl in rows:
        sheet.append(
            [name, str(dose), None if dipl is None else str(dipl), "200", "1", "190", "2", "180"]
        )
    sheet["J2"] = "Threshold "
    sheet["K2"] = "< 9% no significant DIPL"
    workbook.save(path)
    return path


def tested(pairs: list[tuple[str, float]]) -> pl.DataFrame:
    """Build the (cbkid, dose_um) frame ``tested_doses`` returns."""
    return pl.DataFrame(
        {"cbkid": [cbkid for cbkid, _ in pairs], "dose_um": [dose for _, dose in pairs]},
        schema={"cbkid": pl.String, "dose_um": pl.Float64},
    )


def compound_index(rows: list[dict]) -> pl.DataFrame:
    """Build a compound index with the columns precompute writes."""
    columns = ["cbkid", "kind", "name", "broad_moa", "broad_target", "pert_iname"]
    return pl.DataFrame(
        {column: [row.get(column) for row in rows] for column in columns},
        schema=dict.fromkeys(columns, pl.String),
    )


class TableS8Case(SimpleTestCase):
    """Shared temporary directory for workbook fixtures."""

    def setUp(self) -> None:
        """Create a temporary directory for the workbook."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)


class LoadTableS8Tests(TableS8Case):
    """The loader keeps the five measured columns and refuses a malformed sheet."""

    def test_text_doses_parse_as_numbers_and_the_legend_is_dropped(self) -> None:
        """Doses stored as text become floats; only the five measured columns remain."""
        path = write_s8(self.base / "s8.xlsx", [("aspirin", "0.3", 0.4, 100, 80)])

        frame = load_table_s8(path)

        self.assertEqual(
            frame.columns,
            [
                "compound_name",
                "dose_um",
                "morphology_score",
                "cell_count_pct",
                "infection_rate_pct",
            ],
        )
        self.assertEqual(frame["dose_um"].to_list(), [0.3])
        self.assertEqual(frame.schema["dose_um"], pl.Float64)

    def test_a_non_numeric_score_fails_naming_the_column(self) -> None:
        """A score that is not a number stops the run rather than becoming a null."""
        path = write_s8(self.base / "s8.xlsx", [("aspirin", "0.3", "n/a", 100, 80)])

        with self.assertRaisesMessage(ValueError, "morphology_score"):
            load_table_s8(path)

    def test_a_missing_column_fails_naming_it(self) -> None:
        """A workbook without the infection column is not Table S8."""
        workbook = Workbook()
        workbook.active.append(["Compound_name", "Concentration (uM)", "morphology_score"])
        workbook.active.append(["aspirin", "0.3", 0.4])
        path = self.base / "short.xlsx"
        workbook.save(path)

        with self.assertRaisesMessage(ValueError, "Infection rate (%)"):
            load_table_s8(path)


class ReduceToCompoundsTests(TableS8Case):
    """One row per compound: the dose with the highest morphology score."""

    def _reduced(self, rows: list[tuple]) -> pl.DataFrame:
        return reduce_to_compounds(load_table_s8(write_s8(self.base / "s8.xlsx", rows)))

    def test_four_doses_reduce_to_the_best_morphology_dose_with_its_own_readouts(self) -> None:
        """The infection rate and cell count come from the same dose as the score."""
        reduced = self._reduced(
            [
                ("aspirin", "0.1", -0.05, 107, 109),
                ("aspirin", "0.3", 0.39, 103, 87),
                ("aspirin", "1", 0.55, 107, 76),
                ("aspirin", "3", 0.9, 127, 55),
            ]
        )

        self.assertEqual(reduced.height, 1)
        row = reduced.row(0, named=True)
        self.assertEqual(row["dose_um"], 3.0)
        self.assertEqual(row["morphology_score"], 0.9)
        self.assertEqual(row["infection_rate_pct"], 55)
        self.assertEqual(row["cell_count_pct"], 127)

    def test_a_tie_takes_the_lower_dose(self) -> None:
        """Equal best scores resolve to the lower dose, deterministically."""
        reduced = self._reduced([("aspirin", "10", 0.6, 90, 40), ("aspirin", "1", 0.6, 100, 50)])

        self.assertEqual(reduced["dose_um"].to_list(), [1.0])

    def test_a_duplicated_name_and_dose_gives_one_row(self) -> None:
        """Duplicated (name, dose) rows take part in the max and never add rows."""
        reduced = self._reduced(
            [("crizotinib-(S)", "1", 0.2, 100, 90), ("crizotinib-(S)", "1", 0.7, 98, 30)]
        )

        self.assertEqual(reduced.height, 1)
        self.assertEqual(reduced["morphology_score"].to_list(), [0.7])


class LoadTableS9Tests(TableS8Case):
    """The loader keeps the 24 h DIPL readout of the %DIPL sheet and refuses a malformed one."""

    def test_the_24h_columns_are_read_by_sheet_name(self) -> None:
        """Name, dose and 24 h DIPL, as floats, from %DIPL; the 48/72 h and legend go."""
        path = write_s9(self.base / "s9.xlsx", [("aspirin", "0.833333333", "12.5")])

        frame = load_table_s9(path)

        self.assertEqual(frame.columns, ["compound_name", "dose_um", "dipl_24h_pct"])
        self.assertEqual(frame.row(0), ("aspirin", 0.833333333, 12.5))
        self.assertEqual(frame.schema["dose_um"], pl.Float64)
        self.assertEqual(frame.schema["dipl_24h_pct"], pl.Float64)

    def test_names_are_stripped(self) -> None:
        """Stray whitespace around a name cannot break the join."""
        path = write_s9(self.base / "s9.xlsx", [("  aspirin ", "10", "3")])

        self.assertEqual(load_table_s9(path)["compound_name"].to_list(), ["aspirin"])

    def test_a_blank_dipl_cell_becomes_null(self) -> None:
        """S9 leaves a well excluded for toxicity blank: the row stays, its value null."""
        path = write_s9(
            self.base / "s9.xlsx", [("meisoindigo", "10", None), ("meisoindigo", "30", "4")]
        )

        frame = load_table_s9(path)

        self.assertEqual(frame["dipl_24h_pct"].to_list(), [None, 4.0])

    def test_a_non_numeric_value_fails_naming_the_column(self) -> None:
        """Text in the DIPL column stops the run rather than becoming a null."""
        path = write_s9(self.base / "s9.xlsx", [("aspirin", "10", "n/a")])

        with self.assertRaisesMessage(ValueError, "dipl_24h_pct"):
            load_table_s9(path)

    def test_a_missing_column_fails_naming_it(self) -> None:
        """A %DIPL sheet without the 24 h readout is not Table S9."""
        header = [column for column in S9_HEADER if column != "24h DIPL (%)"]
        path = write_s9(self.base / "s9.xlsx", [], header=header)

        with self.assertRaisesMessage(ValueError, "24h DIPL (%)"):
            load_table_s9(path)


class TestedDosesTests(SimpleTestCase):
    """The doses each compound was measured at, read from its treated rows."""

    def test_each_treated_compound_has_its_distinct_measured_doses(self) -> None:
        """Repeated wells collapse; control rows and missing doses are left out."""
        features = pl.DataFrame(
            {
                "cbkid": ["CBK1", "CBK1", "CBK1", "CBK2", "CBK3", "CBK4"],
                "pert_type": ["trt", "trt", "trt", "negcon", "trt", "trt"],
                "cmpd_conc": [0.833333, 0.833333, 10.0, 0.0, None, 3.333333],
            }
        )

        self.assertEqual(
            tested_doses(features).rows(),
            [("CBK1", 0.833333), ("CBK1", 10.0), ("CBK4", 3.333333)],
        )


class TreatedIdsTests(SimpleTestCase):
    """Treatment is read from pert_type, never from the shape of the id."""

    def test_treated_ids_follow_pert_type_not_the_cbcs_prefix(self) -> None:
        """A prefixless treated id is in; a CBCS-shaped id with only controls is out."""
        features = pl.DataFrame(
            {
                "cbkid": ["DO8167002", "DO8167002", "CBK281357", "CBK281357", "CBK100"],
                "pert_type": ["trt", "trt", "negcon", "non-inf", "trt"],
            }
        )

        self.assertEqual(sorted(treated_ids(features)), ["CBK100", "DO8167002"])


class BuildCompoundTableTests(TableS8Case):
    """Rows are the treated compounds; scores join by name and dose, in a stated order."""

    def setUp(self) -> None:
        """Build a small S8 and index covering every join path.

        Every compound was measured at 0.833333 µM, which S8 prints as 1, except
        CBK5: it shares the name toremifene with CBK4 but was measured only at
        10 µM, a dose S8 does not score — the shape of CBK200594J.
        """
        super().setUp()
        self.s8 = load_table_s8(
            write_s8(
                self.base / "s8.xlsx",
                [
                    ("aspirin", "1", 0.8, 100, 20),
                    ("fluphenazine", "1", 0.4, 90, 70),
                    ("Triparanol", "1", 0.6, 95, 45),
                    ("toremifene", "1", 0.7, 99, 35),
                    ("DMSO", "1", 0.0, 100, 100),
                ],
            )
        )
        self.index = compound_index(
            [
                {"cbkid": "CBK1", "kind": "compound", "name": "Aspirin", "pert_iname": "aspirin"},
                {"cbkid": "CBK2", "kind": "compound", "pert_iname": "Fluphenazine"},
                {"cbkid": "CBK3", "kind": "compound", "name": "triparanol"},
                {"cbkid": "CBK4", "kind": "compound", "pert_iname": "toremifene"},
                {"cbkid": "CBK5", "kind": "compound", "pert_iname": "toremifene"},
                {"cbkid": "CBK6", "kind": "compound", "name": "unscreened"},
                {"cbkid": "DO8167002", "kind": "control", "pert_iname": "Nirmatrelvir"},
                {"cbkid": "CBK281357", "kind": "compound"},
            ]
        )
        treated = ["CBK1", "CBK2", "CBK3", "CBK4", "CBK5", "CBK6", "DO8167002"]
        self.doses = tested(
            [(cbkid, 0.833333) for cbkid in treated if cbkid != "CBK5"] + [("CBK5", 10.0)]
        )
        self.table, self.report = build_compound_table(self.index, treated, self.s8, self.doses)

    def _row(self, cbkid: str, table: pl.DataFrame | None = None) -> dict:
        table = self.table if table is None else table
        return table.filter(pl.col("cbkid") == cbkid).row(0, named=True)

    def _build(
        self,
        s8_rows: list[tuple],
        doses: list[tuple[str, float]],
        s9_rows: list[tuple] | None = None,
    ) -> tuple[pl.DataFrame, dict]:
        """Build a table for aspirin (CBK1) and toremifene (CBK4, CBK5) from these rows."""
        index = compound_index(
            [
                {"cbkid": "CBK1", "kind": "compound", "pert_iname": "aspirin"},
                {"cbkid": "CBK4", "kind": "compound", "pert_iname": "toremifene"},
                {"cbkid": "CBK5", "kind": "compound", "pert_iname": "toremifene"},
            ]
        )
        s8 = load_table_s8(write_s8(self.base / "s8-case.xlsx", s8_rows))
        s9 = (
            load_table_s9(write_s9(self.base / "s9-case.xlsx", s9_rows))
            if s9_rows is not None
            else None
        )
        return build_compound_table(index, ["CBK1", "CBK4", "CBK5"], s8, tested(doses), s9)

    def test_rows_are_exactly_the_treated_ids(self) -> None:
        """The control-only id is absent and the prefixless treated id is present."""
        cbkids = self.table["cbkid"].to_list()

        self.assertIn("DO8167002", cbkids)
        self.assertNotIn("CBK281357", cbkids)
        self.assertEqual(self.report["n_rows"], 7)

    def test_names_join_exact_then_case_folded_then_on_the_index_name(self) -> None:
        """Each fallback recovers its own compound."""
        self.assertEqual(self._row("CBK1")["morphology_score"], 0.8)
        self.assertEqual(self._row("CBK2")["morphology_score"], 0.4)
        self.assertEqual(self._row("CBK3")["morphology_score"], 0.6)

    def test_an_unscored_compound_keeps_its_row_with_null_scores(self) -> None:
        """A compound outside Table S8 is kept, with every score null."""
        row = self._row("CBK6")

        self.assertIsNone(row["morphology_score"])
        self.assertIsNone(row["infection_rate_pct"])
        self.assertIsNone(row["cell_count_pct"])
        self.assertIsNone(row["dose_um"])

    def test_the_report_counts_scores_and_names_unmatched_and_shared_names(self) -> None:
        """Unmatched S8 names, shared names and name-without-dose ids are reported."""
        self.assertEqual(self.report["n_rows"], 7)
        self.assertEqual(self.report["n_scored"], 4)
        self.assertEqual(self.report["n_dipl"], 0)
        self.assertEqual(self.report["unmatched_names"], ["DMSO"])
        self.assertEqual(self.report["shared_names"], ["toremifene"])
        self.assertEqual(self.report["name_but_not_dose"], ["CBK5"])

    def test_a_name_with_no_shared_dose_stays_unscored(self) -> None:
        """CBK5 matches toremifene by name, but S8 never scored its 10 µM dose."""
        row = self._row("CBK5")

        self.assertIsNone(row["morphology_score"])
        self.assertIsNone(row["infection_rate_pct"])
        self.assertIsNone(row["cell_count_pct"])
        self.assertIsNone(row["dose_um"])
        self.assertEqual(self._row("CBK4")["morphology_score"], 0.7)

    def test_a_shared_name_never_scores_across_doses(self) -> None:
        """Each id takes the best score among its own doses, never another id's dose."""
        table, report = self._build(
            [("toremifene", "1", 0.6, 100, 40), ("toremifene", "3", 0.9, 80, 10)],
            [("CBK4", 0.833333), ("CBK5", 3.333333)],
        )

        self.assertEqual(
            (self._row("CBK4", table)["morphology_score"], self._row("CBK4", table)["dose_um"]),
            (0.6, 0.833333),
        )
        self.assertEqual(
            (self._row("CBK5", table)["morphology_score"], self._row("CBK5", table)["dose_um"]),
            (0.9, 3.333333),
        )
        self.assertEqual(report["name_but_not_dose"], [])

    def test_s8s_rounded_doses_join_the_measured_ones_and_the_table_shows_the_measured(
        self,
    ) -> None:
        """S8's 1 and 3 are the measured 0.833333 and 3.333333; 0.008 joins by rounding."""
        for s8_dose, measured in (("1", 0.8333333333), ("3", 3.333333), ("0.008", 0.008333)):
            with self.subTest(s8_dose=s8_dose):
                table, _ = self._build([("aspirin", s8_dose, 0.8, 100, 20)], [("CBK1", measured)])

                self.assertEqual(self._row("CBK1", table)["morphology_score"], 0.8)
                self.assertEqual(self._row("CBK1", table)["dose_um"], measured)

    def test_an_unmapped_s8_dose_does_not_join_a_neighbouring_measured_dose(self) -> None:
        """S8's 1 is 0.833333, so a compound measured at exactly 1 µM gets no score."""
        table, report = self._build([("aspirin", "1", 0.8, 100, 20)], [("CBK1", 1.0)])

        self.assertIsNone(self._row("CBK1", table)["morphology_score"])
        self.assertEqual(report["name_but_not_dose"], ["CBK1"])

    def test_dipl_is_taken_at_the_rows_dose(self) -> None:
        """The DIPL of the best-morphology dose, never a value from another dose."""
        table, _ = self._build(
            [
                ("aspirin", "1", 0.8, 100, 20),
                ("aspirin", "0.3", 0.1, 104, 95),
                ("toremifene", "0.1", 0.7, 99, 35),
                ("toremifene", "10", 0.2, 90, 70),
            ],
            [("CBK1", 0.833333), ("CBK1", 0.3), ("CBK4", 0.1), ("CBK4", 10.0)],
            [
                ("aspirin", "0.833333333", "15"),
                ("aspirin", "0.3", "2"),
                ("toremifene", "10", "40"),
            ],
        )

        self.assertEqual(self._row("CBK1", table)["dipl_24h_pct"], 15.0)
        self.assertEqual(self._row("CBK4", table)["dose_um"], 0.1)
        self.assertIsNone(self._row("CBK4", table)["dipl_24h_pct"])

    def test_a_repeated_name_and_dose_takes_the_highest_dipl(self) -> None:
        """S9 repeats some (name, dose) pairs: the higher reading wins, a blank never does."""
        table, report = self._build(
            [("aspirin", "10", 0.8, 100, 20)],
            [("CBK1", 10.0)],
            [("aspirin", "10", "5"), ("aspirin", "10", None), ("aspirin", "10", "30")],
        )

        self.assertEqual(self._row("CBK1", table)["dipl_24h_pct"], 30.0)
        self.assertEqual(table.height, 3)
        self.assertEqual(report["n_dipl"], 1)

    def test_the_report_counts_dipl_rows(self) -> None:
        """n_dipl counts rows with a value; unscored and unmeasured rows are not counted."""
        table, report = self._build(
            [("aspirin", "10", 0.8, 100, 20), ("toremifene", "10", 0.5, 100, 50)],
            [("CBK1", 10.0), ("CBK4", 10.0), ("CBK5", 30.0)],
            [("aspirin", "10", "12"), ("toremifene", "30", "50")],
        )

        self.assertEqual((report["n_rows"], report["n_scored"], report["n_dipl"]), (3, 2, 1))
        self.assertEqual(report["name_but_not_dose"], ["CBK5"])
        self.assertIsNone(self._row("CBK5", table)["dipl_24h_pct"])

    def test_without_table_s9_the_dipl_column_is_null(self) -> None:
        """The column is always there, so the page and the export keep one shape."""
        self.assertIn("dipl_24h_pct", self.table.columns)
        self.assertEqual(self.table["dipl_24h_pct"].null_count(), self.table.height)
        self.assertEqual(self.table.schema["dipl_24h_pct"], pl.Float64)

    def test_a_row_without_a_cbcs_name_is_named_by_its_pert_iname(self) -> None:
        """Nirmatrelvir's Name cell reads its own name; a CBCS name still wins."""
        self.assertEqual(self._row("DO8167002")["name"], "Nirmatrelvir")
        self.assertEqual(self._row("CBK2")["name"], "Fluphenazine")
        self.assertEqual(self._row("CBK1")["name"], "Aspirin")
        self.assertEqual(self._row("CBK3")["name"], "triparanol")

    def test_a_blank_cbcs_name_falls_back_too(self) -> None:
        """A whitespace-only name is no name."""
        index = compound_index(
            [{"cbkid": "DO8167002", "kind": "compound", "name": " ", "pert_iname": "Nirmatrelvir"}]
        )
        table, _ = build_compound_table(index, ["DO8167002"], self.s8, self.doses)

        self.assertEqual(table["name"].to_list(), ["Nirmatrelvir"])

    def test_a_blank_pert_iname_is_no_name_either(self) -> None:
        """With no CBCS name and a whitespace-only pert_iname the Name is null, as the label is."""
        index = compound_index([{"cbkid": "DO8167002", "kind": "compound", "pert_iname": " "}])
        table, _ = build_compound_table(index, ["DO8167002"], self.s8, self.doses)

        self.assertEqual(table["name"].to_list(), [None])
        self.assertEqual(
            compound_label("DO8167002", name=None, pert_iname=" ", kind="compound"), "DO8167002"
        )


class BuildDoseTableTests(TableS8Case):
    """Every measured dose gets a row, scored by name and dose as the compound table is."""

    def setUp(self) -> None:
        """Aspirin at three doses, one S8 left unscored; toremifene's 3 µM pair repeated.

        CBK1 aspirin is measured at 0.3, 0.833333 and 10 µM, and S8 scores the first
        two. CBK4 toremifene is measured at 0.833333 and 3.333333 µM, and S8 prints
        its 3 µM pair twice with different values, as it does crizotinib-(S)'s. CBK6
        is outside S8, as nirmatrelvir is. Table S9 repeats aspirin's 0.3 µM pair.
        """
        super().setUp()
        self.s8 = load_table_s8(
            write_s8(
                self.base / "s8.xlsx",
                [
                    ("aspirin", "0.3", 0.2, 104, 90),
                    ("aspirin", "1", 0.8, 100, 20),
                    ("toremifene", "1", 0.4, 99, 60),
                    ("toremifene", "3", 0.6, 70, 30),
                    ("toremifene", "3", 0.9, 50, 10),
                ],
            )
        )
        self.s9 = load_table_s9(
            write_s9(
                self.base / "s9.xlsx",
                [
                    ("aspirin", "0.3", "4"),
                    ("aspirin", "0.3", "7"),
                    ("aspirin", "0.833333333", "15"),
                    ("toremifene", "3.333333", "22"),
                ],
            )
        )
        self.index = compound_index(
            [
                {"cbkid": "CBK1", "kind": "compound", "pert_iname": "aspirin"},
                {"cbkid": "CBK4", "kind": "compound", "pert_iname": "toremifene"},
                {"cbkid": "CBK6", "kind": "compound", "name": "unscreened"},
            ]
        )
        self.treated = ["CBK1", "CBK4", "CBK6"]
        self.doses = tested(
            [
                ("CBK1", 0.3),
                ("CBK1", 0.833333),
                ("CBK1", 10.0),
                ("CBK4", 0.833333),
                ("CBK4", 3.333333),
                ("CBK6", 1.0),
                ("CBK6", 10.0),
            ]
        )
        self.table, self.report = build_dose_table(
            self.index, self.treated, self.s8, self.doses, self.s9
        )

    def _row(self, cbkid: str, dose: float) -> dict:
        rows = self.table.filter((pl.col("cbkid") == cbkid) & (pl.col("dose_um") == dose))
        self.assertEqual(rows.height, 1, f"{cbkid} at {dose}")
        return rows.row(0, named=True)

    def test_each_measured_dose_is_one_row_in_the_tables_columns(self) -> None:
        """Seven measured pairs, seven rows, sorted by compound then dose."""
        self.assertEqual(self.table.columns, TABLE_COLUMNS)
        self.assertEqual(
            list(zip(self.table["cbkid"], self.table["dose_um"], strict=True)),
            [
                ("CBK1", 0.3),
                ("CBK1", 0.833333),
                ("CBK1", 10.0),
                ("CBK4", 0.833333),
                ("CBK4", 3.333333),
                ("CBK6", 1.0),
                ("CBK6", 10.0),
            ],
        )

    def test_a_dose_s8_did_not_score_keeps_its_dose_and_reads_not_reported(self) -> None:
        """Aspirin's 10 µM is measured but unscored: its scores are null, its dose shown."""
        row = self._row("CBK1", 10.0)

        self.assertIsNone(row["morphology_score"])
        self.assertIsNone(row["infection_rate_pct"])
        self.assertIsNone(row["cell_count_pct"])
        self.assertEqual(
            table_rows(self.table.filter(pl.col("cbkid") == "CBK1"))[2][5:8], [NOT_REPORTED] * 3
        )

    def test_each_dose_carries_its_own_s8_readouts(self) -> None:
        """Scores, infection rate and cell count all come from the row's own dose."""
        row = self._row("CBK1", 0.3)

        self.assertEqual(
            (row["morphology_score"], row["infection_rate_pct"], row["cell_count_pct"]),
            (0.2, 90.0, 104.0),
        )

    def test_a_repeated_pair_takes_the_row_with_the_highest_morphology_score(self) -> None:
        """Toremifene's 3 µM pair repeats: one row, and its readouts are the 0.9 row's."""
        row = self._row("CBK4", 3.333333)

        self.assertEqual(
            (row["morphology_score"], row["infection_rate_pct"], row["cell_count_pct"]),
            (0.9, 10.0, 50.0),
        )

    def test_the_best_rows_equal_the_compound_tables(self) -> None:
        """Each compound's best-morphology dose row is exactly its compound-table row."""
        compounds, _ = build_compound_table(self.index, self.treated, self.s8, self.doses, self.s9)
        best = (
            self.table.filter(pl.col("morphology_score").is_not_null())
            .sort(["cbkid", "morphology_score", "dose_um"], descending=[False, True, False])
            .group_by("cbkid", maintain_order=True)
            .first()
        )

        self.assertEqual(
            best.to_dicts(),
            compounds.filter(pl.col("morphology_score").is_not_null()).to_dicts(),
        )

    def test_dipl_is_taken_at_each_rows_dose_the_higher_where_s9_repeats(self) -> None:
        """S9's 0.3 µM pair repeats as 4 and 7; a dose S9 lacks reads null."""
        self.assertEqual(self._row("CBK1", 0.3)["dipl_24h_pct"], 7.0)
        self.assertEqual(self._row("CBK1", 0.833333)["dipl_24h_pct"], 15.0)
        self.assertIsNone(self._row("CBK1", 10.0)["dipl_24h_pct"])
        self.assertEqual(self._row("CBK4", 3.333333)["dipl_24h_pct"], 22.0)
        self.assertIsNone(self._row("CBK4", 0.833333)["dipl_24h_pct"])

    def test_a_compound_unscored_at_every_dose_has_one_row_per_measured_dose(self) -> None:
        """CBK6 is outside S8 and keeps both its doses, every score null."""
        rows = self.table.filter(pl.col("cbkid") == "CBK6")

        self.assertEqual(rows["dose_um"].to_list(), [1.0, 10.0])
        self.assertEqual(rows["morphology_score"].null_count(), 2)
        self.assertEqual(rows["name"].to_list(), ["unscreened", "unscreened"])

    def test_a_compound_with_no_measured_dose_keeps_one_row(self) -> None:
        """Every treated compound of the default view appears in this one too."""
        table, report = build_dose_table(
            self.index, self.treated, self.s8, tested([("CBK1", 0.3)]), self.s9
        )

        self.assertEqual(table["cbkid"].to_list(), ["CBK1", "CBK4", "CBK6"])
        self.assertIsNone(table.filter(pl.col("cbkid") == "CBK6")["dose_um"][0])
        self.assertEqual(report["n_compounds"], 3)

    def test_the_report_counts_rows_and_names_the_repeated_pairs(self) -> None:
        """Rows, compounds, scored and DIPL rows; each repeating name with its dose count."""
        self.assertEqual(
            {key: self.report[key] for key in ("n_rows", "n_compounds", "n_scored", "n_dipl")},
            {"n_rows": 7, "n_compounds": 3, "n_scored": 4, "n_dipl": 3},
        )
        self.assertEqual(self.report["repeated_pairs"], {"toremifene": 1})


def four_compounds() -> pl.DataFrame:
    """Build a four-row compound table with one unscored compound."""
    return pl.DataFrame(
        {
            "cbkid": ["CBK1", "CBK2", "CBK3", "CBK4"],
            "name": ["alpha", "beta", "gamma", "delta"],
            "broad_moa": ["kinase inhibitor", None, "kinase inhibitor", None],
            "broad_target": [None, None, None, None],
            "morphology_score": [0.9, 0.5, 0.2, None],
            "infection_rate_pct": [20.0, 50.0, 90.0, None],
            "cell_count_pct": [100.0, 95.0, 30.0, None],
            "dose_um": [1.0, 3.0, 10.0, None],
            "dipl_24h_pct": [5.0, 25.0, 150.0, None],
        },
        schema_overrides={"broad_moa": pl.String, "broad_target": pl.String},
    )


class SelectRowsTests(SimpleTestCase):
    """One selection serves the view and the export."""

    def setUp(self) -> None:
        """Build a four-row table with one unscored compound."""
        self.frame = four_compounds()

    def _cbkids(self, params: dict) -> list[str]:
        return select_rows(self.frame, params)["cbkid"].to_list()

    def test_each_range_filter_narrows_and_the_two_compose(self) -> None:
        """Morphology and infection ranges each narrow; together they intersect."""
        self.assertEqual(sorted(self._cbkids({"morph_min": "0.4"})), ["CBK1", "CBK2"])
        self.assertEqual(sorted(self._cbkids({"inf_max": "60"})), ["CBK1", "CBK2"])
        self.assertEqual(self._cbkids({"morph_min": "0.4", "inf_max": "30"}), ["CBK1"])

    def test_the_preset_is_morphology_above_the_threshold_exclusive(self) -> None:
        """0.5 itself is not a hit: Table S8 prints '>0.5'."""
        self.assertEqual(HIT_THRESHOLD, 0.5)
        self.assertEqual(self._cbkids({"hits": "1"}), ["CBK1"])

    def test_a_non_numeric_bound_is_ignored(self) -> None:
        """A malformed bound filters nothing rather than failing the page."""
        self.assertEqual(len(self._cbkids({"morph_min": "abc"})), 4)

    def test_unscored_rows_sort_last_in_both_directions(self) -> None:
        """Sorting never puts a 'not reported' row first."""
        self.assertEqual(self._cbkids({"sort": "-morphology_score"})[-1], "CBK4")
        self.assertEqual(self._cbkids({"sort": "morphology_score"})[-1], "CBK4")
        self.assertEqual(self._cbkids({"sort": "morphology_score"})[0], "CBK3")

    def test_search_uses_the_shared_tables_semantics_on_the_display_cells(self) -> None:
        """A case-insensitive substring over rendered cells, composed with the ranges."""
        self.assertEqual(sorted(self._cbkids({"search": "KINASE"})), ["CBK1", "CBK3"])
        self.assertEqual(self._cbkids({"search": "kinase", "morph_min": "0.4"}), ["CBK1"])
        self.assertEqual(self._cbkids({"search": "not reported"}), ["CBK4"])

    def test_the_dipl_range_filter_narrows_and_composes(self) -> None:
        """Each DIPL bound is inclusive; an unmeasured row never passes a bound."""
        self.assertEqual(sorted(self._cbkids({"dipl_min": "9"})), ["CBK2", "CBK3"])
        self.assertEqual(self._cbkids({"dipl_max": "20"}), ["CBK1"])
        self.assertEqual(self._cbkids({"dipl_min": "9", "dipl_max": "100"}), ["CBK2"])
        self.assertEqual(self._cbkids({"dipl_min": "25", "morph_min": "0.4"}), ["CBK2"])

    def test_the_dipl_sort_puts_unscored_rows_last(self) -> None:
        """Highest or lowest first, the unmeasured row sorts last."""
        self.assertEqual(self._cbkids({"sort": "-dipl_24h_pct"}), ["CBK3", "CBK2", "CBK1", "CBK4"])
        self.assertEqual(self._cbkids({"sort": "dipl_24h_pct"}), ["CBK1", "CBK2", "CBK3", "CBK4"])


class SelectDoseRowsTests(SimpleTestCase):
    """The row switch picks the frame; every control then applies to each dose row."""

    def setUp(self) -> None:
        """Build the four compounds and their doses: CBK1 at three, CBK2 at two, CBK4 unscored."""
        self.frame = four_compounds()
        self.doses = pl.DataFrame(
            {
                "cbkid": ["CBK1", "CBK1", "CBK1", "CBK2", "CBK2", "CBK3", "CBK4"],
                "name": ["alpha"] * 3 + ["beta"] * 2 + ["gamma", "delta"],
                "broad_moa": ["kinase inhibitor"] * 3 + [None, None, "kinase inhibitor", None],
                "broad_target": [None] * 7,
                "morphology_score": [0.6, 0.9, 0.2, 0.5, 0.6, 0.2, None],
                "infection_rate_pct": [40.0, 20.0, 95.0, 50.0, 45.0, 90.0, None],
                "cell_count_pct": [100.0, 100.0, 60.0, 95.0, 90.0, 30.0, None],
                "dose_um": [0.3, 1.0, 10.0, 3.0, 10.0, 10.0, 10.0],
                "dipl_24h_pct": [2.0, 5.0, 40.0, 25.0, 30.0, 150.0, None],
            },
            schema_overrides={"broad_moa": pl.String, "broad_target": pl.String},
        )

    def _pairs(self, params: dict, doses: pl.DataFrame | None = None) -> list[tuple]:
        selected = select_rows(self.frame, params, self.doses if doses is None else doses)
        return list(zip(selected["cbkid"], selected["dose_um"], strict=True))

    def test_the_default_view_is_the_compound_table_unchanged(self) -> None:
        """With the dose frame at hand but not chosen, the selection is today's."""
        for params in ({}, {"doses": "best"}, {"doses": "nonsense"}, {"sort": "compound"}):
            with self.subTest(params=params):
                self.assertTrue(
                    select_rows(self.frame, params, self.doses).equals(
                        select_rows(self.frame, params)
                    )
                )

    def test_every_dose_selects_the_dose_rows(self) -> None:
        """doses=all reads the dose frame: seven rows, best score first."""
        self.assertEqual(
            self._pairs({"doses": "all"}),
            [
                ("CBK1", 1.0),
                ("CBK1", 0.3),
                ("CBK2", 10.0),
                ("CBK2", 3.0),
                ("CBK1", 10.0),
                ("CBK3", 10.0),
                ("CBK4", 10.0),
            ],
        )

    def test_without_a_dose_frame_every_dose_falls_back_to_the_default(self) -> None:
        """A generation without doses.parquet answers doses=all with the compound rows."""
        self.assertTrue(
            select_rows(self.frame, {"doses": "all"}, None).equals(select_rows(self.frame, {}))
        )

    def test_hits_only_keeps_each_dose_above_the_threshold(self) -> None:
        """Hits are dose rows above 0.5, so a compound may show some doses and not others."""
        self.assertEqual(
            sorted(self._pairs({"doses": "all", "hits": "1"})),
            [("CBK1", 0.3), ("CBK1", 1.0), ("CBK2", 10.0)],
        )

    def test_search_and_ranges_apply_to_each_dose_row(self) -> None:
        """A range keeps the doses inside it; a search matches each dose row's cells."""
        self.assertEqual(
            sorted(self._pairs({"doses": "all", "inf_max": "45"})),
            [("CBK1", 0.3), ("CBK1", 1.0), ("CBK2", 10.0)],
        )
        self.assertEqual(
            sorted(self._pairs({"doses": "all", "search": "beta", "dipl_min": "26"})),
            [("CBK2", 10.0)],
        )

    def test_compound_then_dose_lists_each_compounds_doses_lowest_first(self) -> None:
        """The new sort groups a compound's rows, lowest dose first."""
        self.assertIn(("compound", "Compound, then dose"), SORT_OPTIONS)
        self.assertEqual(
            self._pairs({"doses": "all", "sort": "compound"}),
            [
                ("CBK1", 0.3),
                ("CBK1", 1.0),
                ("CBK1", 10.0),
                ("CBK2", 3.0),
                ("CBK2", 10.0),
                ("CBK3", 10.0),
                ("CBK4", 10.0),
            ],
        )

    def test_ties_break_on_compound_id_then_dose(self) -> None:
        """Equal scores list by compound id, then by dose, whatever the input order."""
        tied = self.doses.with_columns(pl.lit(0.7).alias("morphology_score")).reverse()

        self.assertEqual(
            self._pairs({"doses": "all"}, tied),
            [
                ("CBK1", 0.3),
                ("CBK1", 1.0),
                ("CBK1", 10.0),
                ("CBK2", 3.0),
                ("CBK2", 10.0),
                ("CBK3", 10.0),
                ("CBK4", 10.0),
            ],
        )

    def test_filter_state_carries_the_switch(self) -> None:
        """The form re-renders the view chosen; anything else is the default."""
        self.assertEqual(filter_state({"doses": "all"})["doses"], "all")
        self.assertEqual(filter_state({})["doses"], "best")
        self.assertEqual(filter_state({"doses": "nonsense"})["doses"], "best")


NUMERIC_COLUMNS = [
    "dose_um",
    "morphology_score",
    "infection_rate_pct",
    "cell_count_pct",
    "dipl_24h_pct",
]


class TableRowsTests(SimpleTestCase):
    """Display cells: dose straight after the name, a missing score 'not reported', never zero."""

    def test_the_headers_are_the_nine_with_dose_third_and_dipl_last(self) -> None:
        """Dose follows Name, with the micromolar unit; S9's 24 h DIPL closes the row."""
        self.assertEqual(
            TABLE_HEADERS,
            [
                "Compound id",
                "Name",
                "Dose (µM)",
                "Mechanism (broad MoA)",
                "Target",
                "Morphology score",
                "Infection rate (%)",
                "Cell count (%)",
                "24 h DIPL (%)",
            ],
        )
        self.assertEqual(TABLE_COLUMNS.index("dose_um"), 2)
        self.assertEqual(TABLE_COLUMNS[-1], "dipl_24h_pct")

    def test_a_scored_row_follows_the_header_order(self) -> None:
        """Each cell sits under its own header, whatever order the frame holds."""
        frame = pl.DataFrame(
            {
                "cbkid": ["CBK1"],
                "name": ["alpha"],
                "broad_moa": ["kinase inhibitor"],
                "broad_target": [None],
                "morphology_score": [0.9],
                "infection_rate_pct": [20.0],
                "cell_count_pct": [95.0],
                "dose_um": [3.333333],
                "dipl_24h_pct": [-3.06],
            },
            schema_overrides={"broad_target": pl.String},
        )

        self.assertEqual(
            table_rows(frame)[0],
            ["CBK1", "alpha", "3.33333", "kinase inhibitor", "", "0.9", "20", "95", "-3.06"],
        )

    def test_a_missing_dipl_reads_not_reported(self) -> None:
        """A scored row whose dose S9 did not measure says so in words, not zero."""
        frame = pl.DataFrame(
            {
                "cbkid": ["CBK1"],
                "name": ["alpha"],
                "dose_um": [0.1],
                "broad_moa": [None],
                "broad_target": [None],
                "morphology_score": [0.9],
                "infection_rate_pct": [20.0],
                "cell_count_pct": [95.0],
                "dipl_24h_pct": [None],
            },
            schema_overrides={
                "broad_moa": pl.String,
                "broad_target": pl.String,
                "dipl_24h_pct": pl.Float64,
            },
        )

        row = table_rows(frame)[0]

        self.assertEqual(row[TABLE_COLUMNS.index("dipl_24h_pct")], NOT_REPORTED)
        self.assertEqual(row.count(NOT_REPORTED), 1)

    def test_missing_scores_render_not_reported_and_never_zero(self) -> None:
        """Every numeric cell of an unscored row says so in words, wherever it sits."""
        frame = pl.DataFrame(
            {
                "cbkid": ["CBK4"],
                "name": [None],
                "broad_moa": [None],
                "broad_target": [None],
                "morphology_score": [None],
                "infection_rate_pct": [None],
                "cell_count_pct": [None],
                "dose_um": [None],
                "dipl_24h_pct": [None],
            },
            schema=dict.fromkeys(["cbkid", "name", "broad_moa", "broad_target"], pl.String)
            | dict.fromkeys(NUMERIC_COLUMNS, pl.Float64),
        )

        row = table_rows(frame)[0]

        self.assertEqual(len(row), len(TABLE_HEADERS))
        self.assertEqual(
            [row[TABLE_COLUMNS.index(column)] for column in NUMERIC_COLUMNS], [NOT_REPORTED] * 5
        )
        self.assertEqual(row.count(NOT_REPORTED), 5)
        self.assertNotIn("0", row)


def page_table(n_rows: int = 30) -> pl.DataFrame:
    """Build a compound table as a pre-2540 artefact carries it: dose last, no DIPL column.

    Scores descend and the last row is unscored.
    """
    scores = [round(1 - index / n_rows, 3) for index in range(n_rows - 1)] + [None]
    return pl.DataFrame(
        {
            "cbkid": [f"CBK{index:03d}" for index in range(n_rows)],
            "name": [f"compound {index}" for index in range(n_rows)],
            "broad_moa": ["kinase inhibitor" if index % 2 else "other" for index in range(n_rows)],
            "broad_target": [None] * n_rows,
            "morphology_score": scores,
            "infection_rate_pct": [None if s is None else 100 * (1 - s) for s in scores],
            "cell_count_pct": [None if s is None else 100.0 for s in scores],
            "dose_um": [None if s is None else 1.0 for s in scores],
        },
        schema_overrides={"broad_target": pl.String},
    )


def page_table_with_dipl(n_rows: int = 30) -> pl.DataFrame:
    """Build the table with DIPL: every third row unmeasured, the others ten times their index."""
    return page_table(n_rows).with_columns(
        pl.Series(
            "dipl_24h_pct",
            [None if index % 3 == 2 else float(10 * index) for index in range(n_rows)],
            dtype=pl.Float64,
        )
    )


def page_doses(n_rows: int = 30) -> pl.DataFrame:
    """Build the dose rows of ``page_table_with_dipl``: each compound at 0.3 and 1 µM.

    1 µM carries the compound row's own scores, so it is the best dose; 0.3 µM
    scores 0.1 less. The unscored compound is unscored at both doses.
    """
    best = (
        page_table_with_dipl(n_rows)
        .select(TABLE_COLUMNS)
        .with_columns(pl.lit(1.0).alias("dose_um"))
    )
    low = best.with_columns(
        pl.lit(0.3).alias("dose_um"),
        (pl.col("morphology_score") - 0.1).alias("morphology_score"),
    )
    return pl.concat([low, best]).sort(["cbkid", "dose_um"])


class TestDrrCompoundTablePage(DrrDownloadRouteTestCase):
    """The table on the page, its htmx route and its filtered export."""

    def write_table(self, frame: pl.DataFrame | None = None) -> pl.DataFrame:
        """Write the table artefact — a pre-2540 one unless given — and return it."""
        frame = page_table() if frame is None else frame
        frame.write_parquet(self.artefacts / "table.parquet")
        return frame

    def write_doses(self) -> pl.DataFrame:
        """Write the compound table with DIPL and its dose rows; return the dose rows."""
        self.write_table(page_table_with_dipl())
        doses = page_doses()
        doses.write_parquet(self.artefacts / "doses.parquet")
        return doses

    @staticmethod
    def row_switch(html: str) -> dict[str, bool]:
        """Map each value of the controls form's row switch to whether it is checked."""
        controls = re.search(
            r'<form id="data-table-drr-compounds-controls".*?</form>', html, re.DOTALL
        ).group(0)
        return {
            re.search(r'value="([^"]*)"', radio).group(1): bool(
                re.search(r"\schecked(?=[\s>])", radio)
            )
            for radio in re.findall(r'<input type="radio" name="doses"[^>]*>', controls)
        }

    def test_the_row_switch_sits_in_the_controls_and_defaults_to_the_best_dose(self) -> None:
        """Two choices above the table, labelled as contracted; one row per compound first."""
        self.write_doses()

        html = self.client.get(self.page.url).content.decode()
        text = self.collapse_space(html)

        self.assertEqual(self.row_switch(html), {"best": True, "all": False})
        self.assertIn("One row per compound, at its best dose", text)
        self.assertIn("Every tested dose", text)
        self.assertLess(
            html.index('name="doses"'), html.index('id="data-table-drr-compounds-content"')
        )

    def test_a_request_for_every_dose_rerenders_the_switch_chosen(self) -> None:
        """The query string carries the view, so a reload or a shared link keeps it."""
        self.write_doses()

        html = self.client.get(self.page.url + "table/?doses=all").content.decode()

        self.assertEqual(self.row_switch(html), {"best": False, "all": True})

    def test_every_dose_shows_one_row_per_compound_and_dose(self) -> None:
        """The default counts compounds; the switch counts every dose row."""
        doses = self.write_doses()

        self.assertEqual(self.total(self.htmx("")), 30)
        response = self.htmx("doses=all&sort=compound&search=CBK001")
        self.assertEqual(self.total(self.htmx("doses=all")), doses.height)
        cells = [
            re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)
            for row in re.findall(r"<tr[^>]*>(.*?)</tr>", response.content.decode(), re.DOTALL)
        ]
        self.assertEqual(
            [[cell.strip() for cell in row[:3]] for row in cells if row],
            [["CBK001", "compound 1", "0.3"], ["CBK001", "compound 1", "1"]],
        )

    def test_hits_only_counts_the_dose_rows_above_the_threshold(self) -> None:
        """In the every-dose view, Hits only keeps doses, not compounds."""
        doses = self.write_doses()
        expected = doses.filter(pl.col("morphology_score") > HIT_THRESHOLD).height

        self.assertEqual(self.total(self.htmx("doses=all&hits=1")), expected)
        self.assertNotEqual(expected, self.total(self.htmx("hits=1")))

    def test_the_export_follows_the_switch(self) -> None:
        """Default: today's rows. Every dose: the dose rows. Each matches its table count."""
        doses = self.write_doses()
        query = "search=kinase&morph_min=0.3"

        default = pl.read_csv(self.download("download/filtered/csv/?" + query).content)
        every = pl.read_csv(self.download("download/filtered/csv/?doses=all&" + query).content)

        self.assertEqual(default.height, self.total(self.htmx(query)))
        self.assertEqual(every.height, self.total(self.htmx("doses=all&" + query)))
        self.assertEqual(
            every.height,
            doses.filter(
                pl.col("broad_moa").str.contains("kinase") & (pl.col("morphology_score") >= 0.3)
            ).height,
        )
        self.assertGreater(every.height, default.height)
        self.assertEqual(every.columns, TABLE_COLUMNS)

    def test_the_default_export_is_byte_for_byte_todays(self) -> None:
        """With the default chosen, doses.parquet changes nothing in the file."""
        self.write_doses()
        with_doses = self.download("download/filtered/csv/?search=kinase").content

        (self.artefacts / "doses.parquet").unlink()
        without = self.download("download/filtered/csv/?search=kinase").content

        self.assertEqual(with_doses, without)

    def test_without_doses_parquet_the_switch_is_hidden_and_every_dose_falls_back(
        self,
    ) -> None:
        """An older generation shows no switch, and doses=all serves the default rows."""
        self.write_table(page_table_with_dipl())

        page = self.client.get(self.page.url)
        response = self.htmx("doses=all")
        exported = pl.read_csv(self.download("download/filtered/csv/?doses=all").content)

        self.assertEqual(self.row_switch(page.content.decode()), {})
        self.assertNotContains(page, "Every tested dose")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.total(response), 30)
        self.assertEqual(exported.height, 30)

    def test_the_introduction_says_what_a_row_is_in_each_view(self) -> None:
        """Criterion 6: the table's own introduction describes both views."""
        self.write_doses()

        page = self.collapse_space(self.client.get(self.page.url).content.decode())

        self.assertIn("By default, each row is one compound tested in this screen", page)
        self.assertIn('With "Every tested dose" chosen, each row is one compound at one dose', page)

    def htmx(self, query: str) -> object:
        """GET the table route as htmx does."""
        return self.client.get(self.page.url + "table/?" + query, HTTP_HX_REQUEST="true")

    @staticmethod
    def total(response: object) -> int:
        """Read the shared partial's 'of N entries' count."""
        return int(re.search(r"of (\d+) entries", response.content.decode()).group(1))

    def test_no_artefact_means_no_section_and_a_404_route(self) -> None:
        """Without table.parquet the page shows no table and the routes do not serve."""
        page = self.client.get(self.page.url)

        self.assertNotContains(page, "drr-compound-table-heading")
        self.assertEqual(self.client.get(self.page.url + "table/").status_code, 404)
        self.assertEqual(self.download("download/filtered/csv/").status_code, 404)

    def test_the_page_states_what_is_missing_and_why(self) -> None:
        """Criterion 3: the absent scores are explained in words, with the source."""
        self.write_table(page_table_with_dipl())

        page = self.collapse_space(self.client.get(self.page.url).content.decode())

        self.assertIn("was not run on this cell line", page)
        self.assertNotIn("not included yet", page)
        self.assertIn("infection rate, cell count and 24 h DIPL at that dose", page)
        self.assertIn("wasn't measured at the row's dose", page)
        self.assertIn("iScience", page)
        self.assertIn("because the study didn't publish a cut-off for this cell line", page)
        self.assertNotIn("Vero E6", page)

    def test_not_reported_names_the_two_unscored_antiviral_references(self) -> None:
        """After the publication cut, the unscored rows are two antivirals, not primary picks."""
        self.write_table(page_table_with_dipl())

        page = self.collapse_space(self.client.get(self.page.url).content.decode())

        self.assertIn(
            "The study tested two antiviral reference compounds without scoring them.", page
        )
        self.assertNotIn("primary screen", page)

    def test_the_dipl_filter_has_its_own_controls_in_the_form(self) -> None:
        """A minimum and a maximum, swapping the table, and two DIPL sort options."""
        self.write_table(page_table_with_dipl())

        html = self.client.get(self.page.url + "table/?dipl_min=9&sort=-dipl_24h_pct").content
        html = html.decode()
        controls = re.search(
            r'<form id="data-table-drr-compounds-controls".*?</form>', html, re.DOTALL
        ).group(0)

        self.assertRegex(controls, r'name="dipl_min" value="9"')
        self.assertIn('name="dipl_max"', controls)
        self.assertRegex(controls, r'<option value="-dipl_24h_pct"\s+selected>')
        self.assertIn('<option value="dipl_24h_pct"', controls)
        self.assertNotIn("preset", controls.lower())

    def test_the_dipl_filter_narrows_the_table_and_the_export_alike(self) -> None:
        """dipl_min/dipl_max select the same rows on the page and in the CSV."""
        frame = self.write_table(page_table_with_dipl())
        query = "dipl_min=100&dipl_max=200"
        expected = frame.filter(pl.col("dipl_24h_pct").is_between(100, 200)).height

        total = self.total(self.htmx(query))
        exported = pl.read_csv(self.download("download/filtered/csv/?" + query).content)

        self.assertEqual(total, expected)
        self.assertEqual(exported.height, expected)
        self.assertTrue(exported["dipl_24h_pct"].is_between(100, 200).all())

    def test_a_pre_2540_artefact_renders_with_dipl_not_reported(self) -> None:
        """A table.parquet written before the DIPL column still renders, and exports it empty."""
        frame = self.write_table()
        self.assertNotIn("dipl_24h_pct", frame.columns)

        page = self.client.get(self.page.url)
        first_row = self.htmx("search=CBK000")
        exported = pl.read_csv(self.download("download/filtered/csv/").content)

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "24 h DIPL (%)")
        cells = re.findall(r"<td[^>]*>(.*?)</td>", first_row.content.decode(), re.DOTALL)
        self.assertEqual(cells[-1].strip(), NOT_REPORTED)
        self.assertEqual(exported["dipl_24h_pct"].null_count(), exported.height)
        filtered = pl.read_csv(self.download("download/filtered/csv/?dipl_min=0").content)
        self.assertEqual((filtered.height, filtered.columns), (0, TABLE_COLUMNS))

    def test_the_swap_targets_exist_and_no_control_targets_the_form(self) -> None:
        """Pagination and controls swap into the content container, never the form."""
        self.write_table()

        html = self.client.get(self.page.url).content.decode()

        self.assertIn('id="data-table-drr-compounds-content"', html)
        self.assertIn('id="data-table-drr-compounds-loading"', html)
        self.assertIn('id="data-table-drr-compounds-controls"', html)
        self.assertNotIn('hx-target="#data-table-drr-compounds-controls"', html)

    def test_an_unscored_compound_reads_not_reported(self) -> None:
        """The unscored row renders the words, not a zero."""
        self.write_table()

        response = self.htmx("search=CBK029")

        self.assertContains(response, NOT_REPORTED)
        self.assertEqual(self.total(response), 1)

    def test_htmx_gets_the_content_partial_and_a_plain_get_the_page(self) -> None:
        """The route answers each kind of request with the right template."""
        self.write_table()

        partial = self.htmx("")
        full = self.client.get(self.page.url + "table/")

        self.assertNotContains(partial, "<html")
        self.assertContains(partial, "<table")
        self.assertContains(full, "<html")
        self.assertContains(full, "drr-compound-table-heading")

    def test_pagination_and_sort_survive_an_active_filter(self) -> None:
        """Page two of a filtered, sorted selection is still filtered and sorted."""
        self.write_table()

        first = self.htmx("morph_min=0.02&sort=morphology_score&per_page=25")
        second = self.htmx("morph_min=0.02&sort=morphology_score&per_page=25&page=2")

        self.assertEqual(self.total(first), self.total(second))
        self.assertContains(first, "CBK028")
        self.assertNotContains(second, "CBK028")
        self.assertNotContains(first, "CBK029")
        self.assertNotContains(second, "CBK029")

    def test_the_export_carries_exactly_the_rows_the_table_counts(self) -> None:
        """Search plus a range filter: the CSV row count equals the table's total."""
        self.write_table()
        query = "search=kinase&morph_min=0.5"

        total = self.total(self.htmx(query))
        csv = self.download("download/filtered/csv/?" + query)

        self.assertEqual(
            csv["Content-Disposition"], 'attachment; filename="compounds-filtered.csv"'
        )
        exported = pl.read_csv(csv.content)
        self.assertEqual(exported.height, total)
        self.assertTrue(exported["broad_moa"].str.contains("kinase").all())

    def test_search_alone_narrows_the_export_too(self) -> None:
        """A search that removes a row removes it from the file as well."""
        self.write_table()

        exported = pl.read_csv(self.download("download/filtered/csv/?search=compound 1").content)

        self.assertEqual(exported.height, self.total(self.htmx("search=compound 1")))
        self.assertLess(exported.height, page_table().height)

    def test_a_compound_without_a_cbcs_name_is_named_in_the_table_and_the_export(self) -> None:
        """The table built by precompute carries the pert_iname fallback to both readers."""
        index = compound_index(
            [
                {"cbkid": "CBK1", "kind": "compound", "name": "Aspirin", "pert_iname": "aspirin"},
                {"cbkid": "DO8167002", "kind": "compound", "pert_iname": "Nirmatrelvir"},
            ]
        )
        s8 = pl.DataFrame(
            {
                "compound_name": ["aspirin"],
                "dose_um": [0.3],
                "morphology_score": [0.8],
                "cell_count_pct": [100.0],
                "infection_rate_pct": [20.0],
            }
        )
        doses = tested([("CBK1", 0.3), ("DO8167002", 0.3)])
        table, _ = build_compound_table(index, ["CBK1", "DO8167002"], s8, doses)
        table.write_parquet(self.artefacts / "table.parquet")

        exported = pl.read_csv(self.download("download/filtered/csv/").content)

        self.assertEqual(
            dict(zip(exported["cbkid"], exported["name"], strict=True)),
            {"CBK1": "Aspirin", "DO8167002": "Nirmatrelvir"},
        )
        self.assertEqual(self.total(self.htmx("search=Nirmatrelvir")), 1)

    def test_the_export_takes_its_column_order_from_the_code(self) -> None:
        """An artefact written with dose last still exports dose third and DIPL last."""
        frame = self.write_table(page_table_with_dipl())
        self.assertNotEqual(frame.columns, TABLE_COLUMNS)

        exported = pl.read_csv(self.download("download/filtered/csv/").content)

        self.assertEqual(exported.columns, TABLE_COLUMNS)
        self.assertEqual(exported.columns[-1], "dipl_24h_pct")
        self.assertEqual(
            exported.filter(pl.col("cbkid") == "CBK001")["dipl_24h_pct"].to_list(), [10.0]
        )

    def test_the_filtered_download_says_what_it_contains(self) -> None:
        """The button has its own sentence, as the page's other downloads do (FREYA-3247).

        It describes the file ``download_filtered_csv`` serves: every row the
        selection keeps rather than one page of it, one compound per row, the
        table's columns under their code names, and a blank where the table's
        cell reads ``NOT_REPORTED``, quoted as the cell spells it.
        """
        self.write_table(page_table_with_dipl())

        html = self.client.get(self.page.url).content.decode()
        button = re.search(r"<button[^>]*>\s*Download filtered rows \(CSV\)", html).group(0)
        note_id = re.search(r'aria-describedby="([^"]+)"', button).group(1)
        note = re.search(rf'<p id="{note_id}"[^>]*>(.*?)</p>', html, re.DOTALL).group(1)
        note = self.collapse_space(note)

        self.assertIn("every compound that matches your current search and filters", note)
        self.assertIn("not only the page shown", note)
        self.assertIn("one row per compound, or per compound and dose", note)
        self.assertIn(f"<code>{TABLE_COLUMNS[0]}</code> for the compound id", note)
        self.assertIn(f'an empty cell where the table says "{NOT_REPORTED}"', note)

    def test_the_header_row_opts_out_of_upper_case_with_dose_third(self) -> None:
        """The DRR wrapper keeps the header's case, so µM never renders as a capital Mu."""
        self.write_table()

        html = self.client.get(self.page.url).content.decode()
        wrapper = re.search(r'<div id="data-table-drr-compounds-content"[^>]*>', html).group(0)
        headers = re.findall(r'<th scope="col">(.*?)</th>', html)

        self.assertIn("[&_thead_tr]:normal-case", wrapper)
        self.assertEqual(headers[2], "Dose (µM)")

    @staticmethod
    def collapse_space(html: str) -> str:
        """Collapse the template's line breaks and indentation to single spaces."""
        return " ".join(html.split())

    def score_methods(self, html: str) -> str:
        """Return the score-methods section, whitespace collapsed."""
        match = re.search(r'<details id="drr-score-methods".*?</details>', html, re.DOTALL)
        self.assertIsNotNone(match, "no score-methods section")
        return self.collapse_space(match.group(0))

    def test_the_score_methods_sit_closed_between_the_introduction_and_the_controls(
        self,
    ) -> None:
        """FREYA-3207 criterion 1: a closed section after the introduction, before the controls."""
        self.write_table()

        html = self.client.get(self.page.url).content.decode()
        self.assertIn("How the scores are calculated", self.score_methods(html))
        opening = re.search(r'<details id="drr-score-methods"[^>]*>', html).group(0)

        self.assertNotRegex(opening, r"\sopen(?=[\s>=])")
        self.assertLess(
            html.index("each row is one compound tested in this screen"), html.index(opening)
        )
        self.assertLess(html.index(opening), html.index('id="data-table-drr-compounds-controls"'))

    def test_the_score_methods_explain_the_four_scores_in_order_and_cite_the_paper(
        self,
    ) -> None:
        """Morphology score, infection rate, cell count, then 24 h DIPL; the paper is the source."""
        self.write_table()

        section = self.score_methods(self.client.get(self.page.url).content.decode())
        terms = re.findall(r"<dt[^>]*>(.*?)</dt>", section)

        self.assertEqual(
            terms, ["Morphology score", "Infection rate (%)", "Cell count (%)", "24 h DIPL (%)"]
        )
        self.assertIn(f"above {HIT_THRESHOLD} as a hit", section)
        self.assertIn("iScience", section)
        self.assertIn("116673", section)
        self.assertIn("the legends of Tables S8 and S9", section)

    def test_the_dipl_method_quotes_table_s9s_bands(self) -> None:
        """No preset: the methods state S9's own four bands, and the filter reaches them."""
        self.write_table()

        section = self.score_methods(self.client.get(self.page.url).content.decode())

        self.assertIn(
            "below 9 % no significant DIPL, 9–20 % low, 20–100 % moderate to high, "
            "and above 100 % very high",
            section,
        )
        self.assertIn("Drug-induced phospholipidosis (DIPL)", section)

    def test_no_table_means_no_score_methods(self) -> None:
        """Without table.parquet the section does not render either."""
        self.assertNotContains(self.client.get(self.page.url), "drr-score-methods")

    def test_the_introduction_no_longer_calls_the_thresholds_an_open_question(self) -> None:
        """FREYA-3207 criterion 3: the group agreed Table S8's threshold on 20 November."""
        self.write_table()

        page = self.collapse_space(self.client.get(self.page.url).content.decode())

        self.assertNotIn("open question", page)
        self.assertIn(f"a morphology score above {HIT_THRESHOLD}, the cut-off the study uses", page)

    def test_the_section_heading_outranks_the_collapsible_title(self) -> None:
        """'Compound scores' matches its sibling sections; the summary reads as a subheading."""
        self.write_table()

        html = self.client.get(self.page.url).content.decode()
        heading = re.search(r'<h2 id="drr-compound-table-heading"[^>]*>', html).group(0)
        summary = re.search(r"<summary\s[^>]*>", self.score_methods(html)).group(0)

        self.assertIn('class="text-2xl"', heading)
        self.assertIn("text-sm", summary)

    def test_the_introduction_names_tables_s8_and_s9_only_in_its_citation(self) -> None:
        """The prose speaks of the study; the paper's tables are named once, as the source."""
        self.write_table()

        html = self.client.get(self.page.url).content.decode()
        intro = re.search(
            r'<div id="drr-compound-table-intro".*?(?=<details id="drr-score-methods")',
            html,
            re.DOTALL,
        ).group(0)
        intro = self.collapse_space(intro)

        self.assertEqual(intro.count("S8"), 1)
        self.assertEqual(intro.count("S9"), 1)
        self.assertIn("iScience</span> 29, 116673, Tables S8 and S9 (CC BY 4.0)", intro)
