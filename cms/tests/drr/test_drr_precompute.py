"""Tests for the drr_precompute management command (FREYA-2556)."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from datetime import date
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import polars as pl
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from openpyxl import Workbook

from cms.snippets.drr_dataset_data import DrrDatasetData
from dashboard_visualisation.drr.channels import (
    CHANNEL_MAPS,
    channel_map,
    figure_feature_columns,
)
from dashboard_visualisation.drr.figures import (
    FIGURE_CLIP_BOUND,
    SNIPPET_FIGURE_BYTE_CEILING,
    clip_figure_values,
)
from dashboard_visualisation.drr.loader import load_feature_table
from dashboard_visualisation.drr.plates import EXCLUDED_PLATES
from dashboard_visualisation.drr.publication import COMPOUND_BASES, PUBLISHED_DATA_BASIS
from dashboard_visualisation.drr.radar import POPULATION_LABELS

# The registered screen: its channel-to-stain map is what the run resolves, and
# an unregistered slug is a failure case of its own below (FREYA-2923).
SLUG = "sars-cov2-a549-ace2-validation"

# Six well-level profiles across two plates, three compounds, and both trt and
# control perturbations. Feature columns span all three compartments and **all
# five** imaging channels, so summary derivation, category aggregation and the
# channel map are all exercised — and a swapped map cannot pass unnoticed. The
# two ``illumCONC`` columns are the infection readout: they are the fixture's
# whole antibody channel, they sit in Intensity and Correlation, and the figure
# basis leaves them out while the downloads keep them. The leading unnamed
# column mirrors the upstream export's row index, and ``Count_nuclei`` sits
# where the export carries it: numeric, but QC metadata rather than a feature.
FEATURE_CSV = (
    ";Metadata_Barcode;Metadata_Well;comp_conc;pert_type;batch_id;cmpd_conc;cbkid;Count_nuclei;"
    "AreaShape_Area_nuclei;Intensity_MeanIntensity_illumCONC_nuclei;"
    "Granularity_1_illumMITO_cells;Correlation_Correlation_illumCONC_illumHOECHST_cytoplasm;"
    "RadialDistribution_MeanFrac_illumSYTO_1of4_cells;"
    "Neighbors_FirstClosestDistance_Adjacent_cells;"
    "Intensity_MeanIntensity_illumPHAandWGA_cells;"
    "Correlation_Correlation_illumHOECHST_illumSYTO_cytoplasm\n"
    "0;P1;A01;10;trt;B1;10;CBK1;1200;1.0;2.0;3.0;0.10;0.50;2.0;4.0;0.60\n"
    "1;P1;A02;10;trt;B1;10;CBK1;1250;1.2;2.1;3.4;0.20;0.60;2.1;4.2;0.62\n"
    "2;P1;A03;10;non-inf;B1;0;CBK2;1400;0.9;1.8;2.9;0.05;0.40;1.9;3.8;0.55\n"
    "3;P2;B01;10;trt;B1;10;CBK3;1150;1.5;2.5;3.9;0.30;0.70;2.4;4.6;0.70\n"
    "4;P2;B02;10;negcon;B1;0;CBK2;1380;0.8;1.7;2.7;0.02;0.35;1.8;3.6;0.52\n"
    "5;P2;B03;10;trt;B1;10;CBK3;1100;1.6;2.6;4.1;0.35;0.75;2.5;4.8;0.72\n"
)

# The fixture's control rows are the two populations the radars contrast: the
# uninfected wells the infection radar plots, and the infected DMSO baseline the
# values are already normalised against. A table missing either fails the run
# (FREYA-2636 criterion 6), which is asserted below.
NON_INFECTED_ROW = "2;P1;A03;10;non-inf;B1;0;CBK2;1400;0.9;1.8;2.9;0.05;0.40;1.9;3.8;0.55\n"

# The fixture's own two feature sets: every numeric feature column, and the
# figure basis with the antibody channel taken out (FREYA-2923).
N_DOWNLOAD_FEATURES = 8
N_FIGURE_FEATURES = 6

# Per-category means of the fixture rows **on the figure basis**, in the input's
# own units: the two control rows (the infected DMSO baseline), the four trt
# rows (the default "compound" radar), and the uninfected row alone (the
# infection radar's own condition). These hold only while the figures run on
# the values as delivered; standardising the columns again drives each of them
# to a z-score around -1 to 1 instead.
#
# Only Intensity and Correlation differ from the download basis, because those
# are the two categories the fixture's antibody columns sit in — so these numbers
# also say which columns the exclusion touched, and which it left alone.
#
# Each category holds exactly one figure-basis column here, so the same numbers
# describe the radar's 24-axis ring: ``RADAR_AXIS_OF_CATEGORY`` names which axis
# each one lands on, and the ring's other 18 axes have no column at all.
RADAR_AXIS_OF_CATEGORY = {
    "AreaShape": "Area/shape N",
    "Intensity": "AGP I",
    "Granularity": "ER G",
    "Correlation": "DNA-RNA",
    "RadialDistribution": "RNA RD",
    "Neighbors": "Neighbors C",
}
NON_INFECTED_CATEGORY_MEANS = {
    "AreaShape": 0.9,
    "Intensity": 3.8,
    "Granularity": 2.9,
    "Correlation": 0.55,
    "RadialDistribution": 0.40,
    "Neighbors": 1.9,
}
CTRL_CATEGORY_MEANS = {
    "AreaShape": 0.85,
    "Intensity": 3.7,
    "Granularity": 2.8,
    "Correlation": 0.535,
    "RadialDistribution": 0.375,
    "Neighbors": 1.85,
}
TRT_CATEGORY_MEANS = {
    "AreaShape": 1.325,
    "Intensity": 4.4,
    "Granularity": 3.6,
    "Correlation": 0.66,
    "RadialDistribution": 0.6375,
    "Neighbors": 2.25,
}
CBK1_CATEGORY_MEANS = {
    "AreaShape": 1.1,
    "Intensity": 4.1,
    "Granularity": 3.2,
    "Correlation": 0.61,
    "RadialDistribution": 0.55,
    "Neighbors": 2.05,
}

# CBK3 is intentionally absent to exercise the unmatched-cbkid path.
METADATA_TSV = (
    "cbkid\tname\tbroad_moa\tbroad_target\tFiles\n"
    "CBK1\tcompoundA\tinhibitor\tTGT1\tcovid-repurpose/a.ome.zarr.zip\n"
    "CBK2\tcompoundB\tnull\tnull\tcovid-repurpose/b.ome.zarr.zip\n"
)

# The deposit's image metadata in miniature: one deposited image per fixture well,
# its barcode carrying the experiment suffix the real file does (FREYA-3008).
PLATE_METADATA_TSV = (
    "Files\tbarcode\twell_id\tcbkid\n"
    "covid-repurpose/P1_SSS-val_2023.ome.zarr.zip\tP1_SSS-val_2023\tA01\tCBK1\n"
    "covid-repurpose/P1_SSS-val_2023.ome.zarr.zip\tP1_SSS-val_2023\tA02\tCBK1\n"
    "covid-repurpose/P1_SSS-val_2023.ome.zarr.zip\tP1_SSS-val_2023\tA03\tCBK2\n"
    "covid-repurpose/P2_SSS-val_2023.ome.zarr.zip\tP2_SSS-val_2023\tB01\tCBK3\n"
    "covid-repurpose/P2_SSS-val_2023.ome.zarr.zip\tP2_SSS-val_2023\tB02\tCBK2\n"
    "covid-repurpose/P2_SSS-val_2023.ome.zarr.zip\tP2_SSS-val_2023\tB03\tCBK3\n"
)

# Two rows on one of the registered screen's never-deposited plates: a treated
# compound seen nowhere else, and an uninfected control. Neither may reach any
# artefact (FREYA-3008 criteria 2 and 4).
EXCLUDED_PLATE_ROWS = (
    "6;P103572;C01;10;trt;B1;10;CBK4;1300;9.0;9.0;9.0;0.90;0.90;9.0;9.0;0.90\n"
    "7;P103572;C02;10;non-inf;B1;0;CBK2;1300;9.0;9.0;9.0;0.90;0.90;9.0;9.0;0.90\n"
)

# The name lookup in miniature (FREYA-2628): one treated compound the feature
# table also holds, one negative control whose "name" is its condition and is
# therefore excluded, and one lookup id absent from the feature table. CBK3 is
# absent from the lookup, so it keeps a null name.
NAME_LOOKUP_ROWS = {
    "cbkid": ["CBK1", "CBK2", "CBK9"],
    "pert_iname": ["remdesivir", "DMSO", "aloxistatin"],
    "pert_type": ["trt", "negcon", "trt"],
}

EXPECTED_FIGURE_IDS = {"pca", "radar_compound", "radar_infected"}
ARTEFACT_SUFFIXES = {".csv", ".parquet", ".json"}

# Figure 3C's ring for a screen with four morphology channels.
RING_AXES = 24


def _radar_axes(figure: dict) -> dict[str, float | None]:
    """Return a radar's values keyed by axis label, minus the closing point."""
    trace = figure["data"][0]
    return dict(zip(trace["theta"][:-1], trace["r"][:-1], strict=True))


class DrrPrecomputeTests(TestCase):
    """Exercise the offline precompute pipeline end-to-end on tiny fixtures."""

    def setUp(self) -> None:
        """Write fixture inputs and set up an isolated media root per test."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.input_path = self.base / "features.csv"
        self.input_path.write_text(FEATURE_CSV, encoding="utf-8")
        self.metadata_path = self.base / "metadata.tsv"
        self.metadata_path.write_text(METADATA_TSV, encoding="utf-8")
        self.plate_metadata_path = self.base / "plates.tsv"
        self.plate_metadata_path.write_text(PLATE_METADATA_TSV, encoding="utf-8")
        self.media = self.base / "media"
        self.out_dir = self.media / "drr" / SLUG
        # Most of these runs leave out Table S8 or the name lookup, which the
        # screen's compound basis needs; the cut has its own class below.
        basis = patch.dict(COMPOUND_BASES, {SLUG: None})
        basis.start()
        self.addCleanup(basis.stop)

    def _write_names(self, names: list[str] | None = None) -> Path:
        """Write the name lookup as a compressed Arrow file, as upstream ships it."""
        rows = dict(NAME_LOOKUP_ROWS)
        if names is not None:
            rows["pert_iname"] = names
        path = self.base / "names.feather"
        pl.DataFrame(rows).write_ipc(path, compression="zstd")
        return path

    def _write_incomplete_input(self) -> None:
        """Blank the uninfected row's AreaShape value, leaving a gap in the feature matrix."""
        self.input_path.write_text(
            FEATURE_CSV.replace("0;CBK2;1400;0.9;", "0;CBK2;1400;;"), encoding="utf-8"
        )

    def _write_out_of_range_input(self) -> None:
        """Push the uninfected row past the clip bound in both directions.

        Its AreaShape and Granularity values become the real table's own measured
        extremes, and both columns
        are in the figure basis. Only this row moves, so every other expectation
        in this module still describes the fixture it was written for.
        """
        self.input_path.write_text(
            FEATURE_CSV.replace(
                "0;CBK2;1400;0.9;1.8;2.9;", "0;CBK2;1400;1814.135748;1.8;-210.759515;"
            ),
            encoding="utf-8",
        )

    def _run(self, slug: str = SLUG, **extra: str) -> None:
        """Invoke drr_precompute against the fixtures with MEDIA_ROOT overridden."""
        with override_settings(MEDIA_ROOT=str(self.media)):
            call_command(
                "drr_precompute",
                slug=slug,
                input=str(self.input_path),
                metadata=str(self.metadata_path),
                plate_metadata=str(self.plate_metadata_path),
                title="Test DRR",
                **extra,
            )

    def _write_table_s8(self, morphology: object = 0.8, best_dose: str = "10") -> Path:
        """Write a two-dose Table S8 naming CBK1's CBCS name, doses stored as text.

        CBK1 is measured at 10 µM only, so its best dose must be 10 for it to score:
        the table joins on name and dose (FREYA-2540).
        """
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(
            [
                "Compound_name",
                "Concentration (uM)",
                "morphology_score",
                "Cell count (%)",
                "Infection rate (%)",
            ]
        )
        sheet.append(["compoundA", best_dose, morphology, 100, 20])
        sheet.append(["compoundA", "0.3", 0.1, 104, 95])
        path = self.base / "s8.xlsx"
        workbook.save(path)
        return path

    def _write_table_s9(self, dipl: str = "12.5") -> Path:
        """Write Table S9's %DIPL sheet: compoundA at CBK1's 10 µM and at a dose it lacks."""
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "%DIPL"
        sheet.append(["Compound_name", "concentration (uM)", "24h DIPL (%)", "24h cell count"])
        sheet.append(["compoundA", "10", dipl, "180"])
        sheet.append(["compoundA", "0.833333333", "99", "200"])
        path = self.base / "s9.xlsx"
        workbook.save(path)
        return path

    def test_artefacts_written(self) -> None:
        """All derived figure and download artefacts are written."""
        self._run()
        for name in ("features.csv", "features.parquet", "compounds.parquet", "summary.json"):
            self.assertTrue((self.out_dir / name).is_file(), name)
        for figure_id in EXPECTED_FIGURE_IDS:
            self.assertTrue((self.out_dir / "figures" / f"{figure_id}.json").is_file(), figure_id)

    def test_data_row_upserted(self) -> None:
        """A DrrDatasetData row is created with figures, summary, and provenance."""
        self._run()
        row = DrrDatasetData.get_data(SLUG)
        self.assertIsNotNone(row)
        self.assertEqual(set(row.data), EXPECTED_FIGURE_IDS)
        self.assertEqual(len(row.source_file_hash), 64)
        self.assertIsNotNone(row.data_updated_at)
        self.assertIsNotNone(row.generated_at)
        self.assertEqual(row.dataset_title, "Test DRR")

    def test_summary_counts(self) -> None:
        """Summary statistics reflect the fixture's compounds, plates, and wells."""
        self._run()
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["n_compounds"], 3)
        self.assertEqual(summary["n_plates"], 2)
        self.assertEqual(summary["n_wells"], 6)
        self.assertEqual(summary["n_profiles"], 6)
        self.assertEqual(summary["n_features"], N_DOWNLOAD_FEATURES)
        self.assertEqual(summary["pert_type_counts"], {"negcon": 1, "non-inf": 1, "trt": 4})
        self.assertEqual(summary["compartments"], ["nuclei", "cells", "cytoplasm"])
        self.assertEqual(summary["source"]["filename"], "features.csv")

    def test_summary_channels_name_stains_not_column_tokens(self) -> None:
        """The panel payload names stains, and marks the channel the figures exclude."""
        self._run()
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertEqual(
            [channel["stain"] for channel in summary["channels"]],
            [
                "Hoechst 33342",
                "SYTO 13/14",
                "Phalloidin + WGA",
                "Concanavalin A",
                "SARS-CoV-2 nucleocapsid antibody",
            ],
        )
        # Assert the pairing, not only the set of names: the two screens use these
        # same two tokens for opposite stains, so a map read the other way round
        # would publish the same five names against the wrong columns.
        stains = {channel["column_tag"]: channel["stain"] for channel in summary["channels"]}
        self.assertEqual(stains["illumMITO"], "Concanavalin A")
        self.assertEqual(stains["illumCONC"], "SARS-CoV-2 nucleocapsid antibody")
        excluded = [
            channel["column_tag"] for channel in summary["channels"] if not channel["in_figures"]
        ]
        self.assertEqual(excluded, ["illumCONC"])

    def test_summary_records_both_feature_sets(self) -> None:
        """Both counts are on record, so the two bases cannot be confused later."""
        self._run()
        feature_sets = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "feature_sets"
        ]

        self.assertEqual(feature_sets["download"]["n_features"], N_DOWNLOAD_FEATURES)
        self.assertEqual(feature_sets["figures"]["n_features"], N_FIGURE_FEATURES)
        self.assertEqual(feature_sets["figures"]["excluded_channels"], ["illumCONC"])
        self.assertEqual(
            feature_sets["figures"]["used_by"],
            ["pca", "radar_compound", "radar_infected"],
        )

    def test_antibody_columns_stay_in_the_downloads(self) -> None:
        """The exclusion is a figure basis, not a data change: the files keep every column."""
        self._run()
        features = pl.read_parquet(self.out_dir / "features.parquet")
        antibody = [column for column in features.columns if "illumCONC" in column]
        header = (self.out_dir / "features.csv").read_text(encoding="utf-8").splitlines()[0]

        self.assertEqual(len(antibody), 2)
        for column in antibody:
            self.assertIn(column, header)

    def test_out_of_range_values_stay_in_the_downloads(self) -> None:
        """The clip is a figure-basis transform, not an input rewrite (FREYA-2968)."""
        self._write_out_of_range_input()
        self._run()

        rows = (self.out_dir / "features.csv").read_text(encoding="utf-8").splitlines()
        self.assertTrue(any("1814.135748" in row for row in rows[1:]))
        self.assertTrue(any("-210.759515" in row for row in rows[1:]))
        features = pl.read_parquet(self.out_dir / "features.parquet")
        self.assertEqual(features["AreaShape_Area_nuclei"].max(), 1814.135748)
        self.assertEqual(features["Granularity_1_illumMITO_cells"].min(), -210.759515)

    def test_summary_states_the_clip_within_the_figure_basis(self) -> None:
        """The bound, what it moved, and the columns it moved most."""
        self._write_out_of_range_input()
        self._run()
        clip = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "feature_sets"
        ]["figures"]["clip"]

        self.assertEqual(clip["lower"], -FIGURE_CLIP_BOUND)
        self.assertEqual(clip["upper"], FIGURE_CLIP_BOUND)
        self.assertEqual(clip["n_values"], 6 * N_FIGURE_FEATURES)
        self.assertEqual(clip["n_values_clipped"], 2)
        self.assertEqual(clip["n_columns_clipped"], 2)
        self.assertEqual(
            clip["most_affected_columns"],
            [
                {"column": "AreaShape_Area_nuclei", "n_clipped": 1},
                {"column": "Granularity_1_illumMITO_cells", "n_clipped": 1},
            ],
        )

    def test_an_out_of_range_value_cannot_reach_a_figure(self) -> None:
        """The infection radar plots 50, not 1814.14, and 50 rather than -210.76.

        Both bounds are exercised on the one row that radar's condition selects,
        and the second also shows the statistic taking the absolute value before
        it averages.
        """
        self._write_out_of_range_input()
        self._run()
        axes = _radar_axes(DrrDatasetData.get_data(SLUG).data["radar_infected"])

        self.assertAlmostEqual(axes["Area/shape N"], FIGURE_CLIP_BOUND, places=6)
        self.assertAlmostEqual(axes["ER G"], FIGURE_CLIP_BOUND, places=6)

    def test_the_clip_report_is_reproducible(self) -> None:
        """Re-running the same input reports the same columns in the same order."""
        self._write_out_of_range_input()
        self._run()
        summary_path = self.out_dir / "summary.json"
        first = json.loads(summary_path.read_text(encoding="utf-8"))["feature_sets"]["figures"]
        first_hash = DrrDatasetData.get_data(SLUG).source_file_hash

        self._run()
        second = json.loads(summary_path.read_text(encoding="utf-8"))["feature_sets"]["figures"]

        self.assertEqual(second, first)
        self.assertEqual(DrrDatasetData.get_data(SLUG).source_file_hash, first_hash)

    def test_the_digest_covers_the_figure_basis_not_only_the_inputs(self) -> None:
        """A computation change busts the render cache though no input moved.

        ``PlotlyFigureBlock`` caches rendered HTML on the input digest for 24
        hours, so without the basis token the page would serve the previous
        figures for a day (FREYA-2968 criterion 4).
        """
        self._run()
        first = DrrDatasetData.get_data(SLUG)
        first_source = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]

        with patch("dashboard_visualisation.drr.figures.FIGURE_CLIP_BOUND", 25.0):
            self._run()
        second = DrrDatasetData.get_data(SLUG)
        second_summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertNotEqual(second.source_file_hash, first.source_file_hash)
        # No input moved, and both input-side digests are there to say so.
        self.assertEqual(second_summary["source"]["sha256"], first_source["sha256"])
        self.assertEqual(second_summary["source"]["inputs_sha256"], first_source["inputs_sha256"])
        self.assertEqual(second_summary["feature_sets"]["figures"]["clip"]["upper"], 25.0)

    def test_renaming_a_population_busts_the_render_cache(self) -> None:
        """A relabelled PCA gets a new digest, so no cached legend outlives it.

        The names are figure content no input carries: a rebuild on unchanged
        inputs would otherwise keep the key, and ``PlotlyFigureBlock`` would serve
        the previous legend for 24 hours (FREYA-3009).
        """
        self._run()
        first = DrrDatasetData.get_data(SLUG)
        first_inputs = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]["inputs_sha256"]

        reworded = {**POPULATION_LABELS, "negcon": "Infected DMSO wells"}
        with patch("dashboard_visualisation.drr.radar.POPULATION_LABELS", reworded):
            self._run()
        second = DrrDatasetData.get_data(SLUG)
        second_inputs = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]["inputs_sha256"]

        self.assertNotEqual(second.source_file_hash, first.source_file_hash)
        self.assertEqual(second_inputs, first_inputs)
        self.assertIn(
            "Infected DMSO wells", [trace["name"] for trace in second.data["pca"]["data"]]
        )

    def test_summary_carries_an_inputs_digest_beside_the_feature_digest(self) -> None:
        """Three provenance digests, each answering a different question."""
        self._run(compound_names=str(self._write_names()))
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))
        row = DrrDatasetData.get_data(SLUG)

        inputs_sha = summary["source"]["inputs_sha256"]
        self.assertEqual(len(inputs_sha), 64)
        # The feature file alone, every input, and every input plus the basis.
        self.assertNotEqual(inputs_sha, summary["source"]["sha256"])
        self.assertNotEqual(inputs_sha, row.source_file_hash)

    def test_a_figure_only_change_leaves_the_data_updated_date_alone(self) -> None:
        """A changed clip bound is not new source data, so the date must not move.

        ``source_file_hash`` covers the figure basis by design, so it cannot also
        decide this date without a figure correction advertising a data update
        (FREYA-2968).
        """
        self._run(data_updated_at="2023-11-24")
        first = DrrDatasetData.get_data(SLUG)

        with patch("dashboard_visualisation.drr.figures.FIGURE_CLIP_BOUND", 25.0):
            self._run()
        second = DrrDatasetData.get_data(SLUG)

        self.assertEqual(second.data_updated_at, date(2023, 11, 24))
        self.assertNotEqual(second.source_file_hash, first.source_file_hash)

    def test_an_input_change_still_moves_the_data_updated_date(self) -> None:
        """The date tracks the inputs, which is the behaviour being preserved."""
        self._run(data_updated_at="2023-11-24")

        self.metadata_path.write_text(
            METADATA_TSV + "CBK3\tcompoundC\tnull\tnull\tcovid-repurpose/c.ome.zarr.zip\n",
            encoding="utf-8",
        )
        self._run()

        self.assertEqual(DrrDatasetData.get_data(SLUG).data_updated_at, timezone.localdate())

    def test_unregistered_slug_writes_nothing(self) -> None:
        """A screen with no channel map fails the run before any artefact exists."""
        with self.assertRaisesMessage(CommandError, "no-such-screen"):
            self._run("no-such-screen")

        self.assertFalse((self.media / "drr" / "no-such-screen").exists())
        self.assertIsNone(DrrDatasetData.get_data("no-such-screen"))

    def test_count_nuclei_is_metadata_not_a_feature(self) -> None:
        """Count_nuclei is QC metadata: out of the feature set, still in the download."""
        self._run()
        table = load_feature_table(self.input_path)
        self.assertIn("Count_nuclei", table.metadata_columns)
        self.assertNotIn("Count_nuclei", table.feature_columns)

        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["n_features"], N_DOWNLOAD_FEATURES)
        features = pl.read_parquet(self.out_dir / "features.parquet")
        self.assertIn("Count_nuclei", features.columns)

    def test_radars_are_not_standardised(self) -> None:
        """Both radar modes plot axis means in the values' own units."""
        self._run()
        figures = DrrDatasetData.get_data(SLUG).data

        for figure_id, expected in (
            ("radar_infected", NON_INFECTED_CATEGORY_MEANS),
            ("radar_compound", TRT_CATEGORY_MEANS),
        ):
            trace = figures[figure_id]["data"][0]
            axes = _radar_axes(figures[figure_id])
            self.assertEqual(len(trace["r"]), RING_AXES + 1, figure_id)
            for category, axis in RADAR_AXIS_OF_CATEGORY.items():
                self.assertAlmostEqual(axes[axis], expected[category], places=6, msg=figure_id)
            # The ring closes on its first axis.
            self.assertEqual(trace["theta"][-1], trace["theta"][0], figure_id)
            self.assertEqual(trace["r"][-1], trace["r"][0], figure_id)

    def test_the_two_radars_plot_different_populations_on_one_ring(self) -> None:
        """The infection radar takes ``non-inf`` alone, not both control rows.

        The distinction is the whole point of the contrast: the ``negcon`` wells
        are the baseline the input is normalised against, so averaging them in
        would pull every axis toward the baseline (FREYA-2636).
        """
        self._run()
        figures = DrrDatasetData.get_data(SLUG).data
        infected = _radar_axes(figures["radar_infected"])

        self.assertAlmostEqual(infected["Area/shape N"], 0.9, places=6)
        self.assertNotAlmostEqual(infected["Area/shape N"], CTRL_CATEGORY_MEANS["AreaShape"])
        self.assertEqual(
            _radar_axes(figures["radar_compound"]).keys(),
            infected.keys(),
        )

    def test_an_axis_with_no_column_is_a_gap_rather_than_a_zero(self) -> None:
        """18 of the ring's 24 axes have no column in this fixture, and plot none."""
        self._run()
        axes = _radar_axes(DrrDatasetData.get_data(SLUG).data["radar_compound"])

        empty = [label for label, value in axes.items() if value is None]

        self.assertEqual(len(axes), RING_AXES)
        self.assertEqual(len(empty), RING_AXES - len(RADAR_AXIS_OF_CATEGORY))
        self.assertNotIn("Area/shape N", empty)

    def test_every_radar_states_which_basis_it_was_computed_on(self) -> None:
        """Both bases, in the payload, so every surface rendering it says so too.

        It sits in ``layout.meta`` rather than in an annotation: the page draws
        it as text under the chart, where it wraps instead of being clipped at
        the plot's edge on a narrow viewport.
        """
        self._run()
        figures = DrrDatasetData.get_data(SLUG).data

        for figure_id in ("radar_infected", "radar_compound"):
            caveat = figures[figure_id]["layout"]["meta"]["caveat"]

            self.assertIn(f"{N_FIGURE_FEATURES:,} morphology features", caveat, figure_id)
            self.assertIn(f"±{FIGURE_CLIP_BOUND:g}", caveat, figure_id)
            self.assertIn(f"all {N_DOWNLOAD_FEATURES:,} features, unclipped", caveat, figure_id)
            self.assertNotIn("annotations", figures[figure_id]["layout"], figure_id)

    def test_a_radar_is_written_for_every_treated_compound(self) -> None:
        """One file per compound with treated wells; the control id gets none."""
        self._run()
        written = sorted(path.stem for path in (self.out_dir / "figures" / "radar").glob("*.json"))

        self.assertEqual(written, ["CBK1", "CBK3"])

    def test_the_per_compound_radars_stay_off_the_snippet(self) -> None:
        """They are on disk and not in ``DrrDatasetData.data``.

        Present on disk is not the assertion that matters: the snippet is one
        ``JSONField`` deserialised whole to render a single figure, and a
        ``RevisionMixin`` that would snapshot the set on every re-run.
        """
        self._run()
        row = DrrDatasetData.get_data(SLUG)

        self.assertEqual(set(row.data), EXPECTED_FIGURE_IDS)
        self.assertNotIn("CBK1", row.data)
        self.assertTrue((self.out_dir / "figures" / "radar" / "CBK1.json").is_file())

    def test_each_per_compound_radar_is_deterministic_and_uid_free(self) -> None:
        """A re-run reproduces the set byte for byte, and no trace carries a uid."""
        self._run()
        path = self.out_dir / "figures" / "radar" / "CBK1.json"
        first = path.read_bytes()

        self._run()

        self.assertEqual(path.read_bytes(), first)
        self.assertNotIn("uid", json.loads(first)["data"][0])

    def test_a_per_compound_radar_plots_only_that_compound(self) -> None:
        """CBK1's radar is CBK1's treated wells, with its doses pooled."""
        self._run()
        axes = _radar_axes(
            json.loads(
                (self.out_dir / "figures" / "radar" / "CBK1.json").read_text(encoding="utf-8")
            )
        )

        for category, axis in RADAR_AXIS_OF_CATEGORY.items():
            self.assertAlmostEqual(axes[axis], CBK1_CATEGORY_MEANS[category], places=6, msg=axis)

    def test_a_radar_names_its_compound_the_way_the_picker_does(self) -> None:
        """One label rule, so the control and the figure it swaps in agree."""
        self._run(compound_names=str(self._write_names()))
        payload = json.loads(
            (self.out_dir / "figures" / "radar" / "CBK1.json").read_text(encoding="utf-8")
        )

        self.assertIn("compoundA (CBK1)", payload["layout"]["title"]["text"])

    def test_a_radar_without_a_cbcs_name_is_titled_by_its_pert_iname(self) -> None:
        """CBK3 has no CBCS row, so its radar is titled from the name lookup."""
        names_path = self.base / "names.feather"
        pl.DataFrame(
            {
                "cbkid": [*NAME_LOOKUP_ROWS["cbkid"], "CBK3"],
                "pert_iname": [*NAME_LOOKUP_ROWS["pert_iname"], "nirmatrelvir"],
                "pert_type": [*NAME_LOOKUP_ROWS["pert_type"], "trt"],
            }
        ).write_ipc(names_path, compression="zstd")
        self._run(compound_names=str(names_path))
        payload = json.loads(
            (self.out_dir / "figures" / "radar" / "CBK3.json").read_text(encoding="utf-8")
        )

        self.assertIn("nirmatrelvir (CBK3)", payload["layout"]["title"]["text"])

    def test_the_index_records_each_radars_artefact_key(self) -> None:
        """The route resolves a reader's cbkid through this column, never by hand."""
        self._run()
        index = pl.read_parquet(self.out_dir / "compounds.parquet")

        keys = dict(zip(index["cbkid"].to_list(), index["radar_key"].to_list(), strict=True))
        self.assertEqual(keys, {"CBK1": "CBK1", "CBK2": None, "CBK3": "CBK3"})

    def test_a_stale_radar_does_not_survive_a_re_run(self) -> None:
        """The set describes this generation, as ``figures/*.json`` already does."""
        self._run()
        stale = self.out_dir / "figures" / "radar" / "CBK404.json"
        stale.write_text("{}", encoding="utf-8")

        self._run()

        self.assertFalse(stale.exists())

    def test_every_snippet_figure_stays_under_the_byte_ceiling(self) -> None:
        """Size is asserted, not assumed: the 33.9 MB panel passed every value test.

        The ceiling is generous against this fixture on purpose — what it pins
        is that a figure whose payload grows by orders of magnitude fails here
        rather than in production.
        """
        self._run()
        row = DrrDatasetData.get_data(SLUG)

        for figure_id, payload in row.data.items():
            size = len(json.dumps(payload).encode("utf-8"))
            self.assertLess(size, SNIPPET_FIGURE_BYTE_CEILING, f"{figure_id}: {size} bytes")

    def test_a_missing_control_population_fails_before_anything_is_written(self) -> None:
        """No uninfected wells, no contrast — and no half-written generation either."""
        self.input_path.write_text(FEATURE_CSV.replace(NON_INFECTED_ROW, ""), encoding="utf-8")

        with self.assertRaisesMessage(CommandError, "non-inf"):
            self._run()

        self.assertFalse(self.out_dir.exists())
        self.assertIsNone(DrrDatasetData.get_data(SLUG))

    def test_a_missing_baseline_population_fails_the_run(self) -> None:
        """The baseline is what the plotted values are deviations from."""
        self.input_path.write_text(FEATURE_CSV.replace(";negcon;", ";trt;"), encoding="utf-8")

        with self.assertRaisesMessage(CommandError, "negcon"):
            self._run()

    def test_a_failed_radar_leaves_the_previous_generation_intact(self) -> None:
        """A second run that cannot build its figures must not replace the first."""
        self._run()
        first = (self.out_dir / "figures" / "radar_infected.json").read_bytes()
        features = (self.out_dir / "features.csv").read_bytes()

        self.input_path.write_text(FEATURE_CSV.replace(NON_INFECTED_ROW, ""), encoding="utf-8")
        with self.assertRaises(CommandError):
            self._run()

        self.assertEqual((self.out_dir / "figures" / "radar_infected.json").read_bytes(), first)
        self.assertEqual((self.out_dir / "features.csv").read_bytes(), features)

    def test_pca_axes_carry_the_variance_they_explain(self) -> None:
        """Each PCA axis states its own share of the variance, as paper Fig 1C does.

        The expected shares come from the eigenvalues of the feature covariance,
        which is the same quantity by a different route: it agrees only while the
        decomposition is mean-centred and left unscaled — and only while it is
        computed on the clipped figure basis, which the second assertion pins down.
        """
        self._run()
        layout = DrrDatasetData.get_data(SLUG).data["pca"]["layout"]

        table = load_feature_table(self.input_path)
        figure_columns = figure_feature_columns(table.feature_columns, channel_map(SLUG))
        expected = self._variance_shares(clip_figure_values(table.numeric_matrix(figure_columns)))

        for axis, component, want in (("xaxis", "PC1", expected[0]), ("yaxis", "PC2", expected[1])):
            title = layout[axis]["title"]["text"]
            match = re.fullmatch(
                rf"{component} \((\d+\.\d)% of the fitted wells' variance\)", title
            )
            self.assertIsNotNone(match, title)
            self.assertEqual(match.group(1), f"{want:.1f}", title)

        # The download basis would have annotated a different share, so the
        # assertion above is sensitive to which basis the figure actually used.
        on_all_columns = self._variance_shares(table.numeric_matrix())
        self.assertNotEqual(f"{on_all_columns[0]:.1f}", f"{expected[0]:.1f}")

    def test_summary_records_the_pca_threshold_and_its_count(self) -> None:
        """``summary.json`` says which wells the PCA fits and how many it leaves out.

        Every fixture well has over a thousand nuclei, so at the agreed 50 none
        is near-empty; at 1,200 the two wells below it are (FREYA-3200).
        """
        self._run()
        default = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        with patch("dashboard_visualisation.drr.figures.NEAR_EMPTY_NUCLEI_THRESHOLD", 1200):
            self._run()
        raised = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertEqual(
            default["feature_sets"]["figures"]["pca_fit"],
            {
                "column": "Count_nuclei",
                "min_nuclei": 50,
                "n_wells_fitted": 6,
                "n_near_empty_wells": 0,
            },
        )
        self.assertEqual(
            raised["feature_sets"]["figures"]["pca_fit"],
            {
                "column": "Count_nuclei",
                "min_nuclei": 1200,
                "n_wells_fitted": 4,
                "n_near_empty_wells": 2,
            },
        )

    def test_the_pca_threshold_leaves_the_downloads_byte_identical(self) -> None:
        """The near-empty wells leave the PCA only: both downloads keep every well."""
        self._run()
        before = {
            name: (self.out_dir / name).read_bytes()
            for name in ("features.csv", "features.parquet")
        }

        with patch("dashboard_visualisation.drr.figures.NEAR_EMPTY_NUCLEI_THRESHOLD", 1200):
            self._run()

        for name, content in before.items():
            self.assertEqual((self.out_dir / name).read_bytes(), content, name)
        self.assertEqual(pl.read_parquet(self.out_dir / "features.parquet").height, 6)

    def test_the_pca_threshold_busts_the_render_cache(self) -> None:
        """A changed threshold moves the snippet digest, though no input moved."""
        self._run()
        first = DrrDatasetData.get_data(SLUG)
        first_inputs = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]["inputs_sha256"]

        with patch("dashboard_visualisation.drr.figures.NEAR_EMPTY_NUCLEI_THRESHOLD", 1200):
            self._run()
        second = DrrDatasetData.get_data(SLUG)
        second_inputs = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]["inputs_sha256"]

        self.assertNotEqual(second.source_file_hash, first.source_file_hash)
        self.assertEqual(second_inputs, first_inputs)

    @staticmethod
    def _variance_shares(matrix: np.ndarray) -> np.ndarray:
        """Return the percent variance of the first two components of a matrix."""
        eigenvalues = np.sort(np.linalg.eigvalsh(np.cov(matrix, rowvar=False, bias=True)))[::-1]
        return 100 * eigenvalues[:2] / eigenvalues.sum()

    def test_missing_feature_values_are_not_imputed(self) -> None:
        """A gap in the feature matrix fails loudly, naming its column, rather than being filled."""
        self._write_incomplete_input()
        with self.assertRaisesMessage(ValueError, "AreaShape_Area_nuclei"):
            self._run()

    def test_incomplete_input_publishes_nothing(self) -> None:
        """A run that cannot build figures leaves no downloadable artefact behind."""
        self._write_incomplete_input()
        with self.assertRaises(ValueError):
            self._run()

        self.assertEqual([path for path in self.out_dir.rglob("*") if path.is_file()], [])
        self.assertIsNone(DrrDatasetData.get_data(SLUG))

    def test_incomplete_rerun_leaves_the_previous_generation_intact(self) -> None:
        """A failed re-run cannot leave a new download beside the old figures."""
        self._run()
        before = {path: path.read_bytes() for path in self.out_dir.rglob("*") if path.is_file()}
        row = DrrDatasetData.get_data(SLUG)

        self._write_incomplete_input()
        with self.assertRaises(ValueError):
            self._run()

        after = {path: path.read_bytes() for path in self.out_dir.rglob("*") if path.is_file()}
        self.assertEqual(after, before)
        reloaded = DrrDatasetData.get_data(SLUG)
        self.assertEqual(reloaded.source_file_hash, row.source_file_hash)
        self.assertEqual(reloaded.data, row.data)

    def test_compound_index_includes_unmatched(self) -> None:
        """Every feature cbkid is indexed; unmatched compounds keep null metadata."""
        self._run()
        compounds = pl.read_parquet(self.out_dir / "compounds.parquet")
        self.assertEqual(compounds.height, 3)
        self.assertEqual(compounds["cbkid"].to_list(), ["CBK1", "CBK2", "CBK3"])
        unmatched = compounds.filter(pl.col("name").is_null())
        self.assertEqual(unmatched["cbkid"].to_list(), ["CBK3"])

    def test_compound_index_has_reconciliation_columns(self) -> None:
        """The index carries the normalized join key and the compound/control kind."""
        self._run()
        compounds = pl.read_parquet(self.out_dir / "compounds.parquet")
        self.assertEqual(
            compounds.columns,
            [
                "cbkid",
                "cbkid_normalized",
                "kind",
                "n_profiles",
                "name",
                "broad_moa",
                "broad_target",
                "radar_key",
                "pca_key",
            ],
        )
        self.assertEqual(compounds["cbkid_normalized"].to_list(), ["CBK1", "CBK2", "CBK3"])
        self.assertEqual(compounds["kind"].to_list(), ["compound", "control", "compound"])

    def test_compound_names_are_joined_when_supplied(self) -> None:
        """The lookup adds pert_iname last; conditions and absent ids stay null."""
        self._run(compound_names=str(self._write_names()))
        compounds = pl.read_parquet(self.out_dir / "compounds.parquet")

        self.assertEqual(
            compounds.columns,
            [
                "cbkid",
                "cbkid_normalized",
                "kind",
                "n_profiles",
                "name",
                "broad_moa",
                "broad_target",
                "pert_iname",
                "radar_key",
                "pca_key",
            ],
        )
        self.assertEqual(compounds["pert_iname"].to_list(), ["remdesivir", None, None])

    def test_summary_has_name_lookup_block(self) -> None:
        """The name_lookup counts describe the join the run actually made."""
        names_path = self._write_names()
        self._run(compound_names=str(names_path))
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))
        lookup = summary["name_lookup"]

        self.assertEqual(lookup["source"], "names.feather")
        self.assertEqual(len(lookup["sha256"]), 64)
        self.assertEqual(lookup["n_lookup_ids"], 2)
        self.assertEqual(lookup["n_named"], 1)
        self.assertEqual(lookup["n_unnamed"], 2)
        self.assertEqual(lookup["n_condition_rows_excluded"], 1)
        self.assertEqual(lookup["n_conflicting_ids"], 0)

    def test_without_compound_names_nothing_changes(self) -> None:
        """Omitted, the flag leaves no name column and a null lookup source."""
        self._run()
        compounds = pl.read_parquet(self.out_dir / "compounds.parquet")
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertNotIn("pert_iname", compounds.columns)
        self.assertIsNone(summary["name_lookup"]["source"])
        self.assertIsNone(summary["name_lookup"]["sha256"])

    def test_compound_names_never_reach_the_downloads(self) -> None:
        """pert_iname is a compound-index column only: the feature artefacts keep their shape."""
        self._run(compound_names=str(self._write_names()))

        features = pl.read_parquet(self.out_dir / "features.parquet")
        self.assertNotIn("pert_iname", features.columns)
        header = (self.out_dir / "features.csv").read_text(encoding="utf-8").splitlines()[0]
        self.assertNotIn("pert_iname", header)

    def test_name_change_busts_snippet_hash_only(self) -> None:
        """A names-only change folds into the snippet hash; summary keeps the feature digest."""
        self._run(compound_names=str(self._write_names()))
        first = DrrDatasetData.get_data(SLUG)
        first_summary_sha = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]["sha256"]

        self._run(compound_names=str(self._write_names(["remdesivir-alt", "DMSO", "aloxistatin"])))
        second = DrrDatasetData.get_data(SLUG)
        second_summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertNotEqual(second.source_file_hash, first.source_file_hash)
        self.assertEqual(second_summary["source"]["sha256"], first_summary_sha)
        compounds = pl.read_parquet(self.out_dir / "compounds.parquet")
        self.assertEqual(compounds["pert_iname"].to_list(), ["remdesivir-alt", None, None])

    def test_summary_has_reconciliation_block(self) -> None:
        """The summary carries the cbkid reconciliation report for editors."""
        self._run()
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))
        recon = summary["compound_reconciliation"]
        self.assertEqual(recon["n_compound_ids"], 2)
        self.assertEqual(recon["n_control_ids"], 1)
        self.assertEqual(recon["n_annotated"], 1)
        self.assertEqual(recon["n_recovered"], 0)
        self.assertEqual(recon["n_unannotated"], 1)
        self.assertEqual(recon["unmatched_cbkids"], ["CBK3"])

    def test_features_parquet_is_cbkid_anchored(self) -> None:
        """The features parquet retains cbkid so per-compound slicing is possible."""
        self._run()
        features = pl.read_parquet(self.out_dir / "features.parquet")
        self.assertIn("cbkid", features.columns)
        self.assertEqual(features.height, 6)

    def test_idempotent(self) -> None:
        """Re-running reproduces an identical hash and figure JSON, without duplicating rows."""
        self._run()
        first = DrrDatasetData.get_data(SLUG)
        first_hash = first.source_file_hash
        first_pca = json.dumps(first.data["pca"], sort_keys=True)

        self._run()
        self.assertEqual(DrrDatasetData.objects.filter(dataset_slug=SLUG).count(), 1)
        second = DrrDatasetData.get_data(SLUG)
        self.assertEqual(second.source_file_hash, first_hash)
        self.assertEqual(json.dumps(second.data["pca"], sort_keys=True), first_pca)

    def test_figures_have_no_trace_uid(self) -> None:
        """Serialised figures drop Plotly's random trace uids (hash stability)."""
        self._run()
        row = DrrDatasetData.get_data(SLUG)
        for payload in row.data.values():
            for trace in payload.get("data", []):
                self.assertNotIn("uid", trace)

    def test_no_raw_images_persisted(self) -> None:
        """Only derived csv/parquet/json artefacts are written; no raw imagery."""
        self._run()
        for path in self.out_dir.rglob("*"):
            if path.is_file():
                self.assertIn(path.suffix, ARTEFACT_SUFFIXES, str(path))

    def test_metadata_change_busts_snippet_hash_only(self) -> None:
        """A metadata-only change folds into the snippet hash; summary keeps the feature digest."""
        self._run()
        first = DrrDatasetData.get_data(SLUG)
        first_summary_sha = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))[
            "source"
        ]["sha256"]

        # Annotate the previously-unmatched CBK3; the feature CSV is untouched.
        self.metadata_path.write_text(
            METADATA_TSV + "CBK3\tcompoundC\tnull\tnull\tcovid-repurpose/c.ome.zarr.zip\n",
            encoding="utf-8",
        )
        self._run()
        second = DrrDatasetData.get_data(SLUG)
        second_summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        # The metadata input is folded into the snippet hash (busts the render cache)...
        self.assertNotEqual(second.source_file_hash, first.source_file_hash)
        # ...while summary.source.sha256 stays the feature-file digest.
        self.assertEqual(second_summary["source"]["sha256"], first_summary_sha)
        # And the reconciliation reflects the new annotation (CBK3 now matched).
        self.assertEqual(second_summary["compound_reconciliation"]["unmatched_cbkids"], [])

    # The published plate basis is the screen's, and it is artefact-wide (FREYA-3008).

    def _artefact_bytes(self) -> dict[str, bytes]:
        """Return every artefact the run wrote, keyed by its path under the dataset."""
        return {
            str(path.relative_to(self.out_dir)): path.read_bytes()
            for path in sorted(self.out_dir.rglob("*"))
            if path.is_file()
        }

    def test_summary_states_the_plate_basis(self) -> None:
        """The run records which basis it used, and that every row has an image."""
        self._run()
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertEqual(
            summary["plate_basis"],
            {
                "n_plates_excluded": 4,
                "n_rows_excluded": 0,
                "n_unresolved_rows": 0,
                "plate_metadata": "plates.tsv",
            },
        )

    def test_excluded_plate_rows_reach_no_artefact(self) -> None:
        """Rows on a never-deposited plate are dropped from downloads, counts and figures."""
        self.input_path.write_text(FEATURE_CSV + EXCLUDED_PLATE_ROWS, encoding="utf-8")
        self._run()
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertEqual(summary["n_profiles"], 6)
        self.assertEqual(summary["n_plates"], 2)
        self.assertEqual(summary["n_compounds"], 3)
        self.assertEqual(summary["pert_type_counts"], {"negcon": 1, "non-inf": 1, "trt": 4})
        self.assertEqual(summary["plate_basis"]["n_rows_excluded"], 2)
        self.assertEqual(summary["plate_basis"]["n_unresolved_rows"], 0)

        features = pl.read_parquet(self.out_dir / "features.parquet")
        self.assertEqual(features.height, 6)
        self.assertNotIn("CBK4", pl.read_parquet(self.out_dir / "compounds.parquet")["cbkid"])
        for name, content in self._artefact_bytes().items():
            self.assertNotIn(b"P103572", content, name)
            self.assertNotIn(b"CBK4", content, name)

    def test_excluded_rows_leave_the_artefacts_as_if_never_there(self) -> None:
        """Beyond the provenance block, the artefacts equal a run without those rows."""
        self._run(data_updated_at="2023-11-24")
        clean = self._artefact_bytes()

        self.input_path.write_text(FEATURE_CSV + EXCLUDED_PLATE_ROWS, encoding="utf-8")
        self._run(data_updated_at="2023-11-24")
        with_excluded = self._artefact_bytes()

        self.assertEqual(sorted(with_excluded), sorted(clean))
        for name in clean:
            if name != "summary.json":
                self.assertEqual(with_excluded[name], clean[name], name)
        first, second = (json.loads(files["summary.json"]) for files in (clean, with_excluded))
        for summary in (first, second):
            del summary["source"]
            del summary["plate_basis"]["n_rows_excluded"]
        self.assertEqual(second, first)

    # The plate manifest's map and root (FREYA-2582).

    def test_the_plate_map_is_written_one_row_per_compound_and_archive(self) -> None:
        """plates.parquet holds (cbkid, plate_stem, archive_path) of treated wells, collapsed."""
        self._run()

        plate_map = pl.read_parquet(self.out_dir / "plates.parquet")

        self.assertEqual(plate_map.columns, ["cbkid", "plate_stem", "archive_path"])
        self.assertEqual(
            plate_map.rows(),
            [
                ("CBK1", "P1", "covid-repurpose/P1_SSS-val_2023.ome.zarr.zip"),
                ("CBK3", "P2", "covid-repurpose/P2_SSS-val_2023.ome.zarr.zip"),
            ],
        )

    def test_summary_records_the_bia_root(self) -> None:
        """The root the run was given is stored, so no template ever holds one."""
        root = "https://ftp.example.org/biostudies/fire/S-BIAD/580/S-BIAD2580"
        self._run(bia_root=root)
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertEqual(summary["plate_manifest"], {"bia_root": root})
        self.assertEqual(DrrDatasetData.get_data(SLUG).summary["plate_manifest"]["bia_root"], root)

    def test_without_a_bia_root_the_key_is_absent(self) -> None:
        """No root, no manifest block: the page withholds the panel."""
        self._run()
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertNotIn("plate_manifest", summary)
        self.assertTrue((self.out_dir / "plates.parquet").is_file())

    def test_a_non_https_bia_root_fails_before_anything_is_written(self) -> None:
        """A plain-http, schemeless or hostless root is refused and nothing is written."""
        for root in ("http://ftp.example.org/x", "ftp.example.org/x", "https:///x"):
            with (
                self.subTest(root=root),
                self.assertRaisesMessage(CommandError, "--bia-root"),
            ):
                self._run(bia_root=root)
            self.assertFalse(self.out_dir.exists(), root)

    def test_a_row_with_no_deposited_image_is_counted(self) -> None:
        """The guard reports rows the deposit cannot name, rather than assuming none."""
        self.plate_metadata_path.write_text(
            PLATE_METADATA_TSV.replace(
                "covid-repurpose/P2_SSS-val_2023.ome.zarr.zip\tP2_SSS-val_2023\tB03\tCBK3\n", ""
            ),
            encoding="utf-8",
        )
        out = StringIO()
        self._run(stdout=out)
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertEqual(summary["plate_basis"]["n_unresolved_rows"], 1)
        self.assertIn("1 published row(s) resolve to no deposited image", out.getvalue())

    def test_unregistered_plate_basis_writes_nothing(self) -> None:
        """A screen with a channel map but no plate basis fails before any artefact exists."""
        with (
            patch.dict(CHANNEL_MAPS, {"other-screen": channel_map(SLUG)}),
            self.assertRaisesMessage(CommandError, "No plate basis is registered"),
        ):
            self._run("other-screen")

        self.assertFalse((self.media / "drr" / "other-screen").exists())
        self.assertIsNone(DrrDatasetData.get_data("other-screen"))

    def test_plate_metadata_missing_a_column_fails(self) -> None:
        """An image-metadata file without well ids cannot check anything, so it stops the run."""
        self.plate_metadata_path.write_text("Files\tbarcode\nx\tP1\n", encoding="utf-8")
        with self.assertRaisesMessage(CommandError, "well_id"):
            self._run()
        self.assertFalse(self.out_dir.exists())

    def test_a_zero_byte_plate_metadata_file_leaves_the_artefacts_untouched(self) -> None:
        """An empty image-metadata file stops a re-run by name, before any write (FREYA-3129)."""
        self._run()
        before = self._artefact_bytes()
        row = DrrDatasetData.get_data(SLUG)

        self.plate_metadata_path.write_bytes(b"")
        with self.assertRaisesMessage(CommandError, str(self.plate_metadata_path)):
            self._run()

        self.assertEqual(self._artefact_bytes(), before)
        reloaded = DrrDatasetData.get_data(SLUG)
        self.assertEqual(reloaded.source_file_hash, row.source_file_hash)
        self.assertEqual(reloaded.data, row.data)

    def test_a_missing_barcode_leaves_the_artefacts_untouched(self) -> None:
        """Null and empty barcodes stop a re-run, counted, before any write (FREYA-3127)."""
        self._run()
        before = self._artefact_bytes()
        row = DrrDatasetData.get_data(SLUG)

        # A bare empty field reads as null, a quoted one as the empty string.
        self.input_path.write_text(
            FEATURE_CSV.replace("0;P1;A01;", "0;;A01;").replace("3;P2;B01;", '3;"";B01;'),
            encoding="utf-8",
        )
        with self.assertRaisesMessage(CommandError, "2 row(s)"):
            self._run()

        self.assertEqual(self._artefact_bytes(), before)
        reloaded = DrrDatasetData.get_data(SLUG)
        self.assertEqual(reloaded.source_file_hash, row.source_file_hash)
        self.assertEqual(reloaded.data, row.data)

    def test_an_unclassifiable_id_leaves_the_artefacts_untouched(self) -> None:
        """An id that is neither compound nor control stops a re-run by name (FREYA-3126)."""
        self._run()
        before = self._artefact_bytes()
        row = DrrDatasetData.get_data(SLUG)

        self.input_path.write_text(
            FEATURE_CSV.replace(";trt;B1;10;CBK3;", ";av_con;B1;10;CBK3;"), encoding="utf-8"
        )
        with self.assertRaisesMessage(CommandError, "CBK3"):
            self._run()

        self.assertEqual(self._artefact_bytes(), before)
        reloaded = DrrDatasetData.get_data(SLUG)
        self.assertEqual(reloaded.source_file_hash, row.source_file_hash)
        self.assertEqual(reloaded.data, row.data)

    def test_plate_metadata_is_an_input_to_the_digests(self) -> None:
        """A changed deposit record moves the inputs digest, as any input does."""
        self._run()
        first = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["source"]

        self.plate_metadata_path.write_text(
            PLATE_METADATA_TSV + "covid-repurpose/P2.ome.zarr.zip\tP2_SSS-val_2023\tB04\tCBK3\n",
            encoding="utf-8",
        )
        self._run()
        second = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["source"]

        self.assertEqual(second["sha256"], first["sha256"])
        self.assertNotEqual(second["inputs_sha256"], first["inputs_sha256"])

    def _digests(self) -> tuple[str, str, str]:
        """Return the feature, inputs and render-cache digests of the last run."""
        source = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["source"]
        return (
            source["sha256"],
            source["inputs_sha256"],
            DrrDatasetData.get_data(SLUG).source_file_hash,
        )

    def test_a_changed_plate_basis_moves_both_digests(self) -> None:
        """Another basis on byte-identical files is another data set (FREYA-3128).

        Every artefact moves with the basis while no input file does, so without
        the basis in both digests the render caches would keep the old figures for
        a day and the data-updated date would not see the change.
        """
        self._run()
        feature_sha, inputs_sha, source_hash = self._digests()

        registered = EXCLUDED_PLATES[SLUG]
        for basis in (registered[1:], ()):
            with self.subTest(basis=basis), patch.dict(EXCLUDED_PLATES, {SLUG: basis}):
                self._run()
                second_feature_sha, second_inputs_sha, second_source_hash = self._digests()

                self.assertEqual(second_feature_sha, feature_sha)
                self.assertNotEqual(second_inputs_sha, inputs_sha)
                self.assertNotEqual(second_source_hash, source_hash)

    def test_the_plate_basis_digest_ignores_the_order_of_its_stems(self) -> None:
        """The basis is a set of plates, so declaring it in another order is no change."""
        self._run()
        first = self._digests()

        with patch.dict(EXCLUDED_PLATES, {SLUG: tuple(reversed(EXCLUDED_PLATES[SLUG]))}):
            self._run()

        self.assertEqual(self._digests(), first)

        # No fixture row sits on an excluded plate, so only the basis itself can
        # move the digests here.
        with patch.dict(EXCLUDED_PLATES, {SLUG: ()}):
            self._run()

        _, inputs_sha, source_hash = self._digests()
        self.assertNotEqual(inputs_sha, first[1])
        self.assertNotEqual(source_hash, first[2])

    def test_an_unchanged_basis_reproduces_both_digests(self) -> None:
        """Same files, same basis: all three digests come out identical."""
        self._run()
        first = self._digests()

        self._run()

        self.assertEqual(self._digests(), first)

    def test_summary_names_no_excluded_stem(self) -> None:
        """The basis reaches the digests only: its stems stay out of summary.json (FREYA-3008)."""
        self._run()
        text = (self.out_dir / "summary.json").read_text(encoding="utf-8")

        for stem in EXCLUDED_PLATES[SLUG]:
            self.assertNotIn(stem, text)
        self.assertNotIn("plate-basis", text)

    def test_table_s8_writes_one_row_per_treated_compound(self) -> None:
        """CBK1 and CBK3 are treated; CBK2 holds only controls and gets no row."""
        self._run(table_s8=str(self._write_table_s8()))

        table = pl.read_parquet(self.out_dir / "table.parquet")
        self.assertEqual(table["cbkid"].to_list(), ["CBK1", "CBK3"])
        cbk1 = table.row(0, named=True)
        self.assertEqual(
            (cbk1["morphology_score"], cbk1["infection_rate_pct"], cbk1["dose_um"]),
            (0.8, 20.0, 10.0),
        )
        self.assertIsNone(table.row(1, named=True)["morphology_score"])

    def test_table_s9_writes_the_dipl_column_at_each_rows_dose(self) -> None:
        """CBK1 takes S9's 10 µM reading, not the higher one at a dose it was not tested at."""
        self._run(table_s8=str(self._write_table_s8()), table_s9=str(self._write_table_s9()))

        table = pl.read_parquet(self.out_dir / "table.parquet")

        self.assertEqual(table["dipl_24h_pct"].to_list(), [12.5, None])

    def test_without_table_s9_the_dipl_column_is_null(self) -> None:
        """The column is written either way, empty, and the summary names no S9 workbook."""
        self._run(table_s8=str(self._write_table_s8()))

        table = pl.read_parquet(self.out_dir / "table.parquet")
        block = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["table"]

        self.assertEqual(table["dipl_24h_pct"].null_count(), table.height)
        self.assertEqual(block["n_dipl"], 0)
        self.assertIsNone(block["table_s9"])

    def test_summary_records_table_s9_and_the_dose_join(self) -> None:
        """The table block names S9 and its digest, counts DIPL rows, lists name-only ids."""
        s9_path = self._write_table_s9()
        self._run(table_s8=str(self._write_table_s8()), table_s9=str(s9_path))
        block = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["table"]

        self.assertEqual(
            block["table_s9"],
            {"filename": "s9.xlsx", "sha256": hashlib.sha256(s9_path.read_bytes()).hexdigest()},
        )
        self.assertEqual(block["n_dipl"], 1)
        self.assertEqual(block["name_but_not_dose"], [])

        self._run(table_s8=str(self._write_table_s8(best_dose="1")), table_s9=str(s9_path))
        block = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["table"]

        self.assertEqual((block["n_scored"], block["n_dipl"]), (0, 0))
        self.assertEqual(block["name_but_not_dose"], ["CBK1"])

    def test_a_changed_table_s9_moves_the_inputs_digest(self) -> None:
        """S9 is an input like S8: another reading is another data set."""
        self._run(table_s8=str(self._write_table_s8()), table_s9=str(self._write_table_s9()))
        first = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self._run(
            table_s8=str(self._write_table_s8()), table_s9=str(self._write_table_s9(dipl="40"))
        )
        second = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertNotEqual(first["source"]["inputs_sha256"], second["source"]["inputs_sha256"])

    def test_table_s9_without_table_s8_fails_before_anything_is_written(self) -> None:
        """S9 only fills a column of the S8 table, so alone it is a mistake, not a no-op."""
        with self.assertRaisesMessage(CommandError, "--table-s9 needs --table-s8"):
            self._run(table_s9=str(self._write_table_s9()))

        self.assertFalse(self.out_dir.exists())

    def test_a_malformed_table_s9_fails_before_anything_is_written(self) -> None:
        """A non-numeric DIPL stops the run with no artefact directory created."""
        with self.assertRaisesMessage(CommandError, "dipl_24h_pct"):
            self._run(
                table_s8=str(self._write_table_s8()),
                table_s9=str(self._write_table_s9(dipl="n/a")),
            )

        self.assertFalse(self.out_dir.exists())

    def test_summary_records_the_table_and_its_source(self) -> None:
        """The table block names the workbook, its digest and what the join did."""
        self._run(table_s8=str(self._write_table_s8()))
        summary = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        block = summary["table"]
        self.assertEqual(block["filename"], "s8.xlsx")
        self.assertEqual(len(block["sha256"]), 64)
        self.assertEqual((block["n_rows"], block["n_scored"]), (2, 1))
        self.assertEqual(block["unmatched_names"], [])

    def test_without_table_s8_no_table_is_written_and_a_stale_one_goes(self) -> None:
        """A run without the workbook leaves no table from an earlier generation."""
        self._run(table_s8=str(self._write_table_s8()))
        with_table = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self._run()
        without = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

        self.assertFalse((self.out_dir / "table.parquet").exists())
        self.assertNotIn("table", without)
        self.assertNotEqual(
            with_table["source"]["inputs_sha256"], without["source"]["inputs_sha256"]
        )

    def _write_two_dose_input(self) -> None:
        """Measure CBK1's second well at 0.3 µM, a dose Table S8 scores at 0.1."""
        self.input_path.write_text(
            FEATURE_CSV.replace("1;P1;A02;10;trt;B1;10;CBK1", "1;P1;A02;10;trt;B1;0.3;CBK1"),
            encoding="utf-8",
        )

    def test_table_s8_writes_one_dose_row_per_measured_dose(self) -> None:
        """CBK1 at 0.3 and 10 µM, CBK3 at 10 µM unscored; table.parquet keeps one row each."""
        self._write_two_dose_input()
        self._run(table_s8=str(self._write_table_s8()), table_s9=str(self._write_table_s9()))

        doses = pl.read_parquet(self.out_dir / "doses.parquet")
        table = pl.read_parquet(self.out_dir / "table.parquet")

        self.assertEqual(
            doses.select("cbkid", "dose_um", "morphology_score", "dipl_24h_pct").rows(),
            [("CBK1", 0.3, 0.1, None), ("CBK1", 10.0, 0.8, 12.5), ("CBK3", 10.0, None, None)],
        )
        self.assertEqual(table["cbkid"].to_list(), ["CBK1", "CBK3"])
        self.assertEqual(table.row(0, named=True), doses.row(1, named=True))

    def test_summary_counts_the_dose_rows(self) -> None:
        """The table block gains the dose rows' counts and the repeated S8 pairs."""
        self._write_two_dose_input()
        self._run(table_s8=str(self._write_table_s8()), table_s9=str(self._write_table_s9()))
        block = json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))["table"]

        self.assertEqual(
            block["doses"],
            {
                "n_rows": 3,
                "n_compounds": 2,
                "n_scored": 2,
                "n_dipl": 1,
                "repeated_pairs": {},
            },
        )
        self.assertEqual((block["n_rows"], block["n_scored"]), (2, 1))

    def test_without_table_s8_no_dose_rows_are_written_and_stale_ones_go(self) -> None:
        """A run without the workbook leaves no doses.parquet from an earlier generation."""
        self._run(table_s8=str(self._write_table_s8()))
        self.assertTrue((self.out_dir / "doses.parquet").is_file())

        self._run()

        self.assertFalse((self.out_dir / "doses.parquet").exists())

    def test_the_workbook_is_never_copied_into_media(self) -> None:
        """Only the derived table lands under media; the xlsx stays where it was."""
        self._run(table_s8=str(self._write_table_s8()))

        self._run(table_s8=str(self._write_table_s8()), table_s9=str(self._write_table_s9()))

        self.assertEqual(list(self.media.rglob("*.xlsx")), [])

    def test_a_malformed_table_s8_fails_before_anything_is_written(self) -> None:
        """A non-numeric score stops the run with no artefact directory created."""
        with self.assertRaisesMessage(CommandError, "morphology_score"):
            self._run(table_s8=str(self._write_table_s8(morphology="n/a")))

        self.assertFalse(self.out_dir.exists())


# One more treated compound for the publication cut: CBK5 is unscored, as CBK3 is,
# but in the authors' input, as nirmatrelvir is. Its well sits on P2 beside CBK3's.
PUBLISHED_UNSCORED_ROW = "6;P2;B04;10;trt;B1;10;CBK5;1180;1.3;2.3;3.5;0.25;0.65;2.2;4.4;0.66\n"
PUBLISHED_UNSCORED_IMAGE = (
    "covid-repurpose/P2_SSS-val_2023.ome.zarr.zip\tP2_SSS-val_2023\tB04\tCBK5\n"
)


def write_publication_inputs(base: Path) -> dict[str, str]:
    """Write the cut's fixture under ``base``: the inputs with CBK5, S8 and the name lookup.

    Table S8 scores CBK1 (``compoundA``) at its measured 10 µM; the name lookup
    adds CBK5, unscored. CBK3 is in neither, so the screen's basis removes it.

    Returns:
        The ``drr_precompute`` options naming each file.
    """
    paths = {
        "input": base / "features.csv",
        "metadata": base / "metadata.tsv",
        "plate_metadata": base / "plates.tsv",
        "compound_names": base / "names.feather",
        "table_s8": base / "s8.xlsx",
    }
    paths["input"].write_text(FEATURE_CSV + PUBLISHED_UNSCORED_ROW, encoding="utf-8")
    paths["metadata"].write_text(METADATA_TSV, encoding="utf-8")
    paths["plate_metadata"].write_text(
        PLATE_METADATA_TSV + PUBLISHED_UNSCORED_IMAGE, encoding="utf-8"
    )
    pl.DataFrame(
        {
            "cbkid": [*NAME_LOOKUP_ROWS["cbkid"], "CBK5"],
            "pert_iname": [*NAME_LOOKUP_ROWS["pert_iname"], "nirmatrelvir"],
            "pert_type": [*NAME_LOOKUP_ROWS["pert_type"], "trt"],
        }
    ).write_ipc(paths["compound_names"], compression="zstd")
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(
        [
            "Compound_name",
            "Concentration (uM)",
            "morphology_score",
            "Cell count (%)",
            "Infection rate (%)",
        ]
    )
    sheet.append(["compoundA", "10", 0.8, 100, 20])
    workbook.save(paths["table_s8"])
    return {key: str(path) for key, path in paths.items()}


class DrrPublicationCutPrecomputeTests(TestCase):
    """The screen's compound basis on a run (C-Q34): CBK1 scored, CBK5 in the input, CBK3 cut."""

    def setUp(self) -> None:
        """Write the cut's fixture and an isolated media root."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.inputs = write_publication_inputs(base)
        self.input_path = Path(self.inputs["input"])
        self.metadata_path = Path(self.inputs["metadata"])
        self.plate_metadata_path = Path(self.inputs["plate_metadata"])
        self.media = base / "media"
        self.out_dir = self.media / "drr" / SLUG

    def _run(self, **extra: object) -> None:
        """Run precompute on the registered screen; an option given as ``None`` is left out."""
        options = {**self.inputs, **extra}
        with override_settings(MEDIA_ROOT=str(self.media)):
            call_command(
                "drr_precompute",
                slug=SLUG,
                title="Test DRR",
                **{key: value for key, value in options.items() if value is not None},
            )

    def _summary(self) -> dict:
        """Return the last run's summary.json."""
        return json.loads((self.out_dir / "summary.json").read_text(encoding="utf-8"))

    def _artefact_bytes(self) -> dict[str, bytes]:
        """Return every artefact the run wrote, keyed by its path under the dataset."""
        return {
            str(path.relative_to(self.out_dir)): path.read_bytes()
            for path in sorted(self.out_dir.rglob("*"))
            if path.is_file()
        }

    def _digests(self) -> tuple[str, str, str]:
        """Return the feature, inputs and render-cache digests of the last run."""
        source = self._summary()["source"]
        return (
            source["sha256"],
            source["inputs_sha256"],
            DrrDatasetData.get_data(SLUG).source_file_hash,
        )

    def test_an_out_of_set_compound_reaches_no_artefact(self) -> None:
        """CBK3 is in no download, index, table, plate map, radar or overlay, nor any file."""
        self._run()

        for name in ("features.parquet", "compounds.parquet", "table.parquet", "plates.parquet"):
            with self.subTest(artefact=name):
                ids = pl.read_parquet(self.out_dir / name)["cbkid"].to_list()
                self.assertNotIn("CBK3", ids)
                self.assertIn("CBK5", ids)
        for name, content in self._artefact_bytes().items():
            self.assertNotIn(b"CBK3", content, name)

    def test_an_unscored_compound_from_the_input_keeps_every_surface(self) -> None:
        """CBK5 keeps its table row, unscored, its radar and its overlay."""
        self._run()

        table = pl.read_parquet(self.out_dir / "table.parquet")
        self.assertEqual(table["cbkid"].to_list(), ["CBK1", "CBK5"])
        self.assertIsNone(table.row(1, named=True)["morphology_score"])
        index = pl.read_parquet(self.out_dir / "compounds.parquet").filter(
            pl.col("cbkid") == "CBK5"
        )
        radar_key, pca_key = index.row(0, named=True)["radar_key"], index["pca_key"][0]
        self.assertTrue((self.out_dir / "figures" / "radar" / f"{radar_key}.json").is_file())
        self.assertTrue(
            (self.out_dir / "figures" / "pca" / "compound" / f"{pca_key}.json").is_file()
        )

    def test_the_cut_removes_the_treated_wells_only(self) -> None:
        """CBK3's two wells go; the controls and the kept compounds' wells stay."""
        self._run()
        summary = self._summary()

        self.assertEqual(summary["n_profiles"], 5)
        self.assertEqual(summary["n_compounds"], 3)
        self.assertEqual(summary["n_plates"], 2)
        self.assertEqual(summary["pert_type_counts"], {"negcon": 1, "non-inf": 1, "trt": 3})
        self.assertEqual(pl.read_csv(self.out_dir / "features.csv").height, 5)

    def test_the_pca_is_refitted_on_the_kept_profiles(self) -> None:
        """The fit counts five wells, not the seven the input holds."""
        self._run()

        self.assertEqual(self._summary()["feature_sets"]["figures"]["pca_fit"]["n_wells_fitted"], 5)

    def test_summary_counts_the_compound_basis(self) -> None:
        """One compound over two wells, counted under the basis's name and never named."""
        self._run()
        summary = self._summary()

        self.assertEqual(
            summary["compound_basis"],
            {"basis": PUBLISHED_DATA_BASIS, "n_compounds_excluded": 1, "n_rows_excluded": 2},
        )
        self.assertNotIn("compound-basis", json.dumps(summary))

    def test_the_console_report_gives_the_counts(self) -> None:
        """The run says what the basis removed."""
        out = StringIO()
        self._run(stdout=out)

        self.assertIn(
            f"compound basis: {PUBLISHED_DATA_BASIS}; 1 compound(s) excluded (2 rows)",
            out.getvalue(),
        )

    def test_a_missing_input_of_the_rule_fails_before_anything_is_written(self) -> None:
        """Without S8 or the authors' input the rule cannot run, so nothing is published."""
        for flag in ("table_s8", "compound_names"):
            with (
                self.subTest(missing=flag),
                self.assertRaisesMessage(CommandError, f"--{flag.replace('_', '-')}"),
            ):
                self._run(**{flag: None})
            self.assertFalse(self.out_dir.exists(), flag)
            self.assertIsNone(DrrDatasetData.get_data(SLUG), flag)

    def test_a_missing_input_leaves_a_previous_generation_intact(self) -> None:
        """A re-run that forgot a flag cannot republish the cut compounds."""
        self._run()
        before = self._artefact_bytes()

        with self.assertRaisesMessage(CommandError, "--compound-names"):
            self._run(compound_names=None)

        self.assertEqual(self._artefact_bytes(), before)

    def test_an_unregistered_compound_basis_writes_nothing(self) -> None:
        """A screen with a channel map and a plate basis but no compound basis fails first."""
        with (
            patch.dict(CHANNEL_MAPS, {"other-screen": channel_map(SLUG)}),
            patch.dict(EXCLUDED_PLATES, {"other-screen": ()}),
            self.assertRaisesMessage(CommandError, "No compound basis is registered"),
            override_settings(MEDIA_ROOT=str(self.media)),
        ):
            call_command(
                "drr_precompute",
                slug="other-screen",
                input=str(self.input_path),
                metadata=str(self.metadata_path),
                plate_metadata=str(self.plate_metadata_path),
            )

        self.assertFalse((self.media / "drr" / "other-screen").exists())
        self.assertIsNone(DrrDatasetData.get_data("other-screen"))

    def test_both_digests_move_when_the_basis_changes(self) -> None:
        """The same files under no rule are another data set; the feature digest holds."""
        self._run()
        feature_sha, inputs_sha, source_hash = self._digests()

        with patch.dict(COMPOUND_BASES, {SLUG: None}):
            self._run()
        second_feature_sha, second_inputs_sha, second_source_hash = self._digests()

        self.assertEqual(second_feature_sha, feature_sha)
        self.assertNotEqual(second_inputs_sha, inputs_sha)
        self.assertNotEqual(second_source_hash, source_hash)

    def test_an_unchanged_basis_reproduces_both_digests(self) -> None:
        """Same files, same basis: all three digests come out identical."""
        self._run()
        first = self._digests()

        self._run()

        self.assertEqual(self._digests(), first)

    def test_the_infection_reference_radar_is_unchanged(self) -> None:
        """It contrasts two control populations, so the cut leaves it byte for byte."""
        with patch.dict(COMPOUND_BASES, {SLUG: None}):
            self._run()
        uncut = DrrDatasetData.get_data(SLUG).data

        self._run()
        cut = DrrDatasetData.get_data(SLUG).data

        self.assertEqual(cut["radar_infected"], uncut["radar_infected"])
        self.assertNotEqual(cut["radar_compound"], uncut["radar_compound"])
