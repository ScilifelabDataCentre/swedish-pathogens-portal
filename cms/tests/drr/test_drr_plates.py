"""Tests for the DRR per-screen plate basis (FREYA-3008) and plate manifest (FREYA-2582)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import polars as pl
from django.test import SimpleTestCase

from dashboard_visualisation.drr.loader import FeatureTable
from dashboard_visualisation.drr.plates import (
    ARCHIVE_GIB,
    EXCLUDED_PLATES,
    PLATE_MAP_COLUMNS,
    build_plate_map,
    exclude_plates,
    excluded_plates,
    load_plate_metadata,
    plate_basis_token,
    plate_manifest,
    unresolved_rows,
)

SLUG = "sars-cov2-a549-ace2-validation"

# The four A549-ACE2 validation plates that were imaged but never deposited.
NEVER_DEPOSITED = ("P103572", "P103573", "P103587", "P103588")


def _table(barcodes: list[str | None], wells: list[str] | None = None) -> FeatureTable:
    """Build a minimal feature table with one row per barcode."""
    frame = pl.DataFrame(
        {
            "Metadata_Barcode": barcodes,
            "Metadata_Well": wells or [f"A{index:02d}" for index in range(1, len(barcodes) + 1)],
            "cbkid": [f"CBK{index}" for index in range(len(barcodes))],
            "AreaShape_Area_nuclei": [float(index) for index in range(len(barcodes))],
        }
    )
    return FeatureTable(
        frame=frame,
        metadata_columns=["Metadata_Barcode", "Metadata_Well", "cbkid"],
        feature_columns=["AreaShape_Area_nuclei"],
    )


class ExcludedPlatesTests(SimpleTestCase):
    """The registry answers per screen, and refuses a screen it does not know."""

    def test_the_validation_screen_leaves_out_its_four_never_deposited_plates(self) -> None:
        """The registered basis is exactly the four stems, in a stable order."""
        self.assertEqual(excluded_plates(SLUG), NEVER_DEPOSITED)

    def test_an_unregistered_slug_raises(self) -> None:
        """No default: a new screen must declare its own basis, even an empty one."""
        with self.assertRaisesMessage(ValueError, "no-such-screen"):
            excluded_plates("no-such-screen")

    def test_every_registered_basis_is_a_tuple_of_bare_stems(self) -> None:
        """A stem with a suffix would never match the feature table's bare barcodes."""
        for slug, stems in EXCLUDED_PLATES.items():
            self.assertIsInstance(stems, tuple, slug)
            for stem in stems:
                self.assertNotIn("_", stem, slug)


class PlateBasisTokenTests(SimpleTestCase):
    """The digest token names a basis as a set of stems (FREYA-3128)."""

    def test_the_token_is_the_sorted_stems(self) -> None:
        """Declaration order does not reach the token."""
        self.assertEqual(
            plate_basis_token(("P103588", "P103572", "P103587", "P103573")),
            "plate-basis:P103572,P103573,P103587,P103588",
        )

    def test_an_empty_basis_is_a_basis_of_its_own(self) -> None:
        """Publishing every plate is a visible answer, distinct from any exclusion."""
        self.assertEqual(plate_basis_token(()), "plate-basis:")
        self.assertNotEqual(plate_basis_token(()), plate_basis_token(NEVER_DEPOSITED))

    def test_a_repeated_stem_is_no_change(self) -> None:
        """The basis is a set: naming a plate twice excludes nothing more."""
        self.assertEqual(plate_basis_token(("P1", "P1")), plate_basis_token(("P1",)))


class ExcludePlatesTests(SimpleTestCase):
    """The filter drops exactly the excluded stems and nothing else."""

    def test_drops_exactly_the_four_stems(self) -> None:
        """Rows on the excluded plates go; rows on every other plate stay, in order."""
        kept_barcodes = ["P103554", "P103571", "P103574", "P1035720"]
        table = _table(["P103554", *NEVER_DEPOSITED, "P103571", "P103574", "P1035720"])

        filtered, n_removed = exclude_plates(table, NEVER_DEPOSITED)

        self.assertEqual(n_removed, 4)
        self.assertEqual(filtered.frame["Metadata_Barcode"].to_list(), kept_barcodes)
        self.assertEqual(filtered.feature_columns, table.feature_columns)
        self.assertEqual(filtered.metadata_columns, table.metadata_columns)

    def test_matches_on_the_stem_of_a_suffixed_barcode(self) -> None:
        """A barcode carrying the deposit's experiment suffix still resolves to its plate."""
        table = _table(["P103572_SSS-val_A549-ACE2_2023-10-24_05.33.40", "P103554"])

        filtered, n_removed = exclude_plates(table, NEVER_DEPOSITED)

        self.assertEqual(n_removed, 1)
        self.assertEqual(filtered.frame["Metadata_Barcode"].to_list(), ["P103554"])

    def test_an_empty_basis_keeps_every_row(self) -> None:
        """An empty tuple is a valid answer: publish every plate."""
        table = _table(list(NEVER_DEPOSITED))

        filtered, n_removed = exclude_plates(table, ())

        self.assertEqual(n_removed, 0)
        self.assertTrue(filtered.frame.equals(table.frame))

    def test_a_null_barcode_raises_counting_the_rows(self) -> None:
        """A row on no plate cannot be classified, so it is refused, not dropped (FREYA-3127)."""
        table = _table([None, "P103554", *NEVER_DEPOSITED, None])

        with self.assertRaisesMessage(ValueError, "2 row(s)"):
            exclude_plates(table, NEVER_DEPOSITED)

    def test_an_empty_barcode_raises_counting_the_rows(self) -> None:
        """An empty barcode names no plate either, even with an empty basis (FREYA-3127)."""
        table = _table(["P103554", ""])

        with self.assertRaisesMessage(ValueError, "1 row(s)"):
            exclude_plates(table, ())


class UnresolvedRowsTests(SimpleTestCase):
    """The guard counts rows the deposit cannot name, on (plate stem, well)."""

    def setUp(self) -> None:
        """Write a two-plate image-metadata file with suffixed barcodes."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "plates.tsv"
        self.path.write_text(
            "Files\tbarcode\twell_id\tname\n"
            "a.zip\tP1_SSS-val_2023-11-24\tA01\tx\n"
            "a.zip\tP1_SSS-val_2023-11-24\tA02\tnull\n"
            "b.zip\tP2_SSS-val_2023-11-25\tB01\tx\n",
            encoding="utf-8",
        )

    def test_loads_unique_stem_and_well_keys(self) -> None:
        """Barcodes are reduced to their stems, and each key carries its archive."""
        metadata = load_plate_metadata(self.path)

        self.assertEqual(metadata.columns, ["plate_stem", "well_id", "archive_path"])
        self.assertEqual(
            metadata.rows(),
            [("P1", "A01", "a.zip"), ("P1", "A02", "a.zip"), ("P2", "B01", "b.zip")],
        )

    def test_counts_zero_when_every_row_has_an_image(self) -> None:
        """Every (plate, well) present in the deposit resolves."""
        table = _table(["P1", "P1", "P2"], ["A01", "A02", "B01"])

        self.assertEqual(unresolved_rows(table, load_plate_metadata(self.path)), 0)

    def test_counts_a_row_on_the_wrong_well_or_an_undeposited_plate(self) -> None:
        """A known plate on an unknown well and an unknown plate both count."""
        table = _table(["P1", "P1", "P3"], ["A01", "B09", "A01"])

        self.assertEqual(unresolved_rows(table, load_plate_metadata(self.path)), 2)

    def test_a_missing_column_raises(self) -> None:
        """A file without well ids cannot answer the question, so it is refused."""
        self.path.write_text("Files\tbarcode\na.zip\tP1\n", encoding="utf-8")

        with self.assertRaisesMessage(ValueError, "well_id"):
            load_plate_metadata(self.path)

    def test_a_zero_byte_file_raises_naming_it(self) -> None:
        """An empty file has no header to check, so it is refused by path (FREYA-3129)."""
        self.path.write_bytes(b"")

        with self.assertRaisesMessage(ValueError, str(self.path)):
            load_plate_metadata(self.path)

    def test_a_header_only_file_loads_as_zero_rows(self) -> None:
        """A header without rows is still a file that answers: every row is unresolved."""
        self.path.write_text("Files\tbarcode\twell_id\n", encoding="utf-8")

        metadata = load_plate_metadata(self.path)

        self.assertEqual(metadata.columns, ["plate_stem", "well_id", "archive_path"])
        self.assertEqual(metadata.height, 0)


# The deposit in miniature for the manifest: three plates, each one archive, with
# the barcode suffix and the ``Files`` value shaped as the real file has them.
MANIFEST_METADATA = pl.DataFrame(
    {
        "plate_stem": ["P1", "P1", "P2", "P2", "P3", "P3"],
        "well_id": ["A01", "A02", "A01", "A02", "A01", "A02"],
        "archive_path": [
            "covid-repurpose/P1_SSS-val.ome.zarr.zip",
            "covid-repurpose/P1_SSS-val.ome.zarr.zip",
            "covid-repurpose/P2_SSS-val.ome.zarr.zip",
            "covid-repurpose/P2_SSS-val.ome.zarr.zip",
            "covid-repurpose/P3_SSS-val.ome.zarr.zip",
            "covid-repurpose/P3_SSS-val.ome.zarr.zip",
        ],
    }
)
BIA_ROOT = "https://ftp.example.org/biostudies/fire/S-BIAD/580/S-BIAD2580"


def _manifest_table() -> FeatureTable:
    """CBK1 on two wells of P1 and one of P2; CBK2 on P2 and P3; a control everywhere."""
    frame = pl.DataFrame(
        {
            "Metadata_Barcode": ["P1", "P1", "P2", "P2", "P3", "P1", "P2", "P3"],
            "Metadata_Well": ["A01", "A02", "A01", "A02", "A01", "A02", "A02", "A02"],
            "pert_type": ["trt"] * 5 + ["negcon"] * 3,
            "cbkid": ["CBK1", "CBK1", "CBK1", "CBK2", "CBK2", "[dmso]", "[dmso]", "[dmso]"],
            "AreaShape_Area_nuclei": [1.0] * 8,
        }
    )
    return FeatureTable(
        frame=frame,
        metadata_columns=["Metadata_Barcode", "Metadata_Well", "pert_type", "cbkid"],
        feature_columns=["AreaShape_Area_nuclei"],
    )


class BuildPlateMapTests(SimpleTestCase):
    """The map holds each compound once per plate archive it sits on."""

    def test_the_map_dedupes_wells_to_one_row_per_compound_and_archive(self) -> None:
        """CBK1's two wells on P1 give one row, and the columns are the artefact's."""
        plate_map = build_plate_map(_manifest_table(), MANIFEST_METADATA)

        self.assertEqual(plate_map.columns, PLATE_MAP_COLUMNS)
        self.assertEqual(
            plate_map.filter(pl.col("cbkid") == "CBK1").rows(),
            [
                ("CBK1", "P1", "covid-repurpose/P1_SSS-val.ome.zarr.zip"),
                ("CBK1", "P2", "covid-repurpose/P2_SSS-val.ome.zarr.zip"),
            ],
        )
        self.assertEqual(plate_map.height, plate_map.unique().height)
        self.assertEqual(plate_map.height, 2 + 2)

    def test_only_treated_wells_are_mapped(self) -> None:
        """Controls never reach the compound table, so their plates are not mapped."""
        plate_map = build_plate_map(_manifest_table(), MANIFEST_METADATA)

        self.assertEqual(sorted(set(plate_map["cbkid"])), ["CBK1", "CBK2"])

    def test_a_row_with_no_deposited_image_maps_to_no_archive(self) -> None:
        """An unresolved (plate, well) adds nothing rather than a null archive."""
        table = _manifest_table()
        frame = table.frame.with_columns(
            pl.when(pl.col("cbkid") == "CBK2")
            .then(pl.lit("Z99"))
            .otherwise(pl.col("Metadata_Well"))
            .alias("Metadata_Well")
        )

        plate_map = build_plate_map(
            FeatureTable(frame, table.metadata_columns, []), MANIFEST_METADATA
        )

        self.assertNotIn("CBK2", plate_map["cbkid"].to_list())
        self.assertEqual(plate_map["archive_path"].null_count(), 0)

    def test_the_raw_id_is_kept_as_the_table_carries_it(self) -> None:
        """Ids are not normalised: the compound table joins on the raw ``cbkid``."""
        table = _manifest_table()
        frame = table.frame.with_columns(pl.col("cbkid").replace({"CBK1": "cbk1 "}))

        plate_map = build_plate_map(
            FeatureTable(frame, table.metadata_columns, []), MANIFEST_METADATA
        )

        self.assertIn("cbk1 ", plate_map["cbkid"].to_list())


class PlateManifestTests(SimpleTestCase):
    """The manifest lists each archive a selection reaches once, with its link and size."""

    def setUp(self) -> None:
        """Build the plate map once per test."""
        self.plate_map = build_plate_map(_manifest_table(), MANIFEST_METADATA)

    def test_one_compound_gives_the_archives_it_sits_on(self) -> None:
        """CBK1 sits on P1 and P2, so it reaches those two archives, sorted."""
        manifest = plate_manifest(self.plate_map, ["CBK1"], BIA_ROOT)

        self.assertEqual(manifest["n_plates"], 2)
        self.assertEqual([archive["plate_stem"] for archive in manifest["archives"]], ["P1", "P2"])

    def test_several_compounds_give_the_union_without_repeats(self) -> None:
        """CBK1 and CBK2 share P2, which is listed once."""
        manifest = plate_manifest(self.plate_map, ["CBK2", "CBK1", "CBK1"], BIA_ROOT)

        self.assertEqual(
            [archive["archive_path"] for archive in manifest["archives"]],
            [
                "covid-repurpose/P1_SSS-val.ome.zarr.zip",
                "covid-repurpose/P2_SSS-val.ome.zarr.zip",
                "covid-repurpose/P3_SSS-val.ome.zarr.zip",
            ],
        )
        self.assertEqual(manifest["n_plates"], 3)
        self.assertEqual(manifest["n_compounds"], 2)

    def test_links_are_built_from_the_stored_root_without_a_doubled_slash(self) -> None:
        """``<root>/Files/<archive_path>``, a trailing slash on the root stripped."""
        manifest = plate_manifest(self.plate_map, ["CBK1"], BIA_ROOT + "/")

        self.assertEqual(
            manifest["archives"][0]["url"],
            BIA_ROOT + "/Files/covid-repurpose/P1_SSS-val.ome.zarr.zip",
        )

    def test_links_never_come_from_the_accession(self) -> None:
        """Another root gives other links: nothing is assembled from the accession."""
        manifest = plate_manifest(self.plate_map, ["CBK1"], "https://mirror.example.org/x")

        for archive in manifest["archives"]:
            self.assertTrue(archive["url"].startswith("https://mirror.example.org/x/Files/"))
            self.assertNotIn("ebi.ac.uk", archive["url"])

    def test_an_empty_selection_reaches_no_plate(self) -> None:
        """No compound, no archive, no size."""
        manifest = plate_manifest(self.plate_map, [], BIA_ROOT)

        self.assertEqual(manifest["archives"], [])
        self.assertEqual((manifest["n_plates"], manifest["total_gib"]), (0, 0))

    def test_the_total_is_one_archive_size_per_plate(self) -> None:
        """N plates read as N x 228 GiB."""
        manifest = plate_manifest(self.plate_map, ["CBK1", "CBK2"], BIA_ROOT)

        self.assertEqual(ARCHIVE_GIB, 228)
        self.assertEqual(manifest["total_gib"], 3 * ARCHIVE_GIB)
