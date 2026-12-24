"""Tests for the DRR plate manifest route and panel (FREYA-2582).

The manifest names the upstream plate archives that hold the compounds the
table's current selection shows. It is built from ``plates.parquet`` and the
root ``summary.json`` stored at precompute time, never from an upstream request.
"""

from __future__ import annotations

import re
import socket
import urllib.request
from unittest.mock import patch

import polars as pl

from cms.snippets.drr_dataset_data import DrrDatasetData
from cms.tests.drr.test_drr_downloads import DrrDownloadRouteTestCase
from cms.tests.drr.test_drr_table import page_doses, page_table

BIA_ROOT = "https://ftp.example.org/biostudies/fire/S-BIAD/580/S-BIAD2580"
N_PLATES = 5


def plate_map(n_rows: int = 30) -> pl.DataFrame:
    """Put each table compound on two neighbouring plates of five, every third on a third."""
    rows = []
    for index in range(n_rows):
        plates = {index % N_PLATES, (index + 1) % N_PLATES}
        if index % 3 == 0:
            plates.add((index + 2) % N_PLATES)
        rows.extend(
            (f"CBK{index:03d}", f"P{plate}", f"covid-repurpose/P{plate}_SSS-val.ome.zarr.zip")
            for plate in sorted(plates)
        )
    return pl.DataFrame(rows, schema=["cbkid", "plate_stem", "archive_path"], orient="row")


class TestDrrPlateManifest(DrrDownloadRouteTestCase):
    """The plates/ route and the panel the compound table carries."""

    def setUp(self) -> None:
        """Write the table and the plate map, and store a root as precompute does."""
        super().setUp()
        page_table().write_parquet(self.artefacts / "table.parquet")
        self.plate_map = plate_map()
        self.plate_map.write_parquet(self.artefacts / "plates.parquet")
        self.data = DrrDatasetData.objects.create(
            dataset_slug=self.page.slug,
            summary={"plate_manifest": {"bia_root": BIA_ROOT}},
        )

    def htmx(self, query: str = "") -> object:
        """GET the manifest route as htmx does."""
        return self.client.get(self.page.url + "plates/?" + query, HTTP_HX_REQUEST="true")

    @staticmethod
    def links(response: object) -> list[str]:
        """Return the archive links a response renders, in order."""
        return re.findall(r'href="([^"]*/Files/[^"]*)"', response.content.decode())

    @staticmethod
    def collapse_space(html: str) -> str:
        """Collapse runs of whitespace so copy can be matched across template line breaks."""
        return re.sub(r"\s+", " ", html)

    def test_the_route_path_has_no_dot_and_ends_in_a_slash(self) -> None:
        """Wagtail's page pattern takes no dot, and every sub-route ends in a slash."""
        subpath = self.page.reverse_subpage("plate_manifest")

        self.assertEqual(subpath, "plates/")
        self.assertNotIn(".", subpath)

    def test_a_filter_lists_exactly_the_archives_of_the_rows_the_csv_carries(self) -> None:
        """The manifest and the filtered download read one selection."""
        query = "search=kinase&morph_min=0.5"
        exported = pl.read_csv(self.download("download/filtered/csv/?" + query).content)
        archives = sorted(
            set(
                self.plate_map.filter(pl.col("cbkid").is_in(exported["cbkid"].to_list()))[
                    "archive_path"
                ]
            )
        )

        response = self.htmx(query)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.links(response), [f"{BIA_ROOT}/Files/{path}" for path in archives])
        self.assertContains(response, f"{len(archives)} plate archives")

    def test_the_links_come_from_the_stored_root(self) -> None:
        """Another stored root gives other links, its trailing slash dropped."""
        self.data.summary = {"plate_manifest": {"bia_root": "https://mirror.example.org/bia/"}}
        self.data.save()

        links = self.links(self.htmx("search=CBK001"))

        self.assertEqual(
            links,
            [
                "https://mirror.example.org/bia/Files/covid-repurpose/P1_SSS-val.ome.zarr.zip",
                "https://mirror.example.org/bia/Files/covid-repurpose/P2_SSS-val.ome.zarr.zip",
            ],
        )

    def test_htmx_gets_the_partial_and_a_plain_get_the_page(self) -> None:
        """The partial alone to htmx; the whole page, the manifest inside, otherwise."""
        partial = self.htmx("search=CBK001")
        full = self.client.get(self.page.url + "plates/?search=CBK001")

        self.assertNotContains(partial, "<html")
        self.assertEqual(len(self.links(partial)), 2)
        self.assertContains(full, "<html")
        self.assertContains(full, "drr-compound-table-heading")
        self.assertContains(full, 'id="drr-plate-manifest"')
        self.assertEqual(self.links(full), self.links(partial))

    def test_no_plate_artefact_is_a_404(self) -> None:
        """Without plates.parquet the route does not serve, to htmx or otherwise."""
        (self.artefacts / "plates.parquet").unlink()

        self.assertEqual(self.htmx().status_code, 404)
        self.assertEqual(self.client.get(self.page.url + "plates/").status_code, 404)

    def test_no_stored_root_is_a_404_and_no_panel(self) -> None:
        """Without a root no link can be built, so neither route nor panel is offered."""
        self.data.summary = {}
        self.data.save()

        self.assertEqual(self.htmx().status_code, 404)
        self.assertNotContains(self.client.get(self.page.url), 'id="drr-plate-manifest"')

    def test_no_data_row_is_a_404(self) -> None:
        """A page with no precompute row has no root either."""
        self.data.delete()

        self.assertEqual(self.htmx().status_code, 404)

    def test_no_upstream_request_is_made_at_render_time(self) -> None:
        """With every outbound connection failing, the manifest and the page still render."""
        refuse = OSError("no outbound connection at render time")
        with (
            patch.object(socket, "create_connection", side_effect=refuse),
            patch.object(socket.socket, "connect", side_effect=refuse),
            patch.object(urllib.request, "urlopen", side_effect=refuse),
        ):
            partial = self.htmx("search=CBK001")
            full = self.client.get(self.page.url)

        self.assertEqual(partial.status_code, 200)
        self.assertEqual(len(self.links(partial)), 2)
        self.assertEqual(full.status_code, 200)

    def test_the_copy_states_size_basis_and_host(self) -> None:
        """Per-plate size and the total, the deposited plates covered, and who serves them."""
        response = self.htmx("search=CBK001")
        html = self.collapse_space(response.content.decode())

        self.assertIn("the archive publishes one bundle per plate, ~228 GiB each", html)
        self.assertIn("2 plate archives, about 456 GiB in total", html)
        self.assertNotIn("cannot serve less", html)
        self.assertNotIn("can't serve less", html)
        self.assertIn(f"covers the {N_PLATES} deposited plates", html)
        self.assertIn("EMBL-EBI", html)
        self.assertIn("governed by that repository's own terms", html)

    def test_one_archive_reads_in_the_singular(self) -> None:
        """A selection on a single plate is one archive, not "1 plate archives"."""
        self.plate_map.filter(pl.col("plate_stem") == "P1").write_parquet(
            self.artefacts / "plates.parquet"
        )

        html = self.collapse_space(self.htmx("search=CBK001").content.decode())

        self.assertIn("1 plate archive, about 228 GiB in total", html)

    def test_one_compound_sits_on_its_archives(self) -> None:
        """A single compound takes the singular verb, not "1 compound ... sit" (FREYA-3247)."""
        html = self.collapse_space(self.htmx("search=CBK001").content.decode())

        self.assertIn("The 1 compound in your selection sits on 2 plate archives", html)

    def test_two_compounds_sit_on_their_archives(self) -> None:
        """Two compounds keep the plural verb."""
        html = self.collapse_space(self.htmx("morph_min=0.95").content.decode())

        self.assertIn("The 2 compounds in your selection sit on 3 plate archives", html)

    def test_both_row_views_give_the_same_plates_and_compound_count(self) -> None:
        """Every dose of a compound sits on that compound's plates: count compounds, not rows."""
        page_doses().write_parquet(self.artefacts / "doses.parquet")

        for query in ("search=CBK001", ""):
            with self.subTest(query=query):
                best = self.htmx(query)
                every = self.htmx("doses=all&" + query)

                self.assertEqual(self.links(every), self.links(best))
                count = re.search(
                    r"The (\d+) compounds? in your selection",
                    self.collapse_space(every.content.decode()),
                ).group(1)
                self.assertIn(f"The {count} compound", self.collapse_space(best.content.decode()))
        self.assertIn(
            "The 1 compound in your selection sits on 2 plate archives",
            self.collapse_space(self.htmx("doses=all&search=CBK001").content.decode()),
        )
        self.assertIn(
            "The 30 compounds in your selection sit on",
            self.collapse_space(self.htmx("doses=all").content.decode()),
        )

    def test_every_dose_follows_its_own_selection_and_counts_its_compounds(self) -> None:
        """morph_max=0.2 keeps 5 compounds' best doses, but 13 dose rows over 8 compounds."""
        page_doses().write_parquet(self.artefacts / "doses.parquet")
        query = "doses=all&morph_max=0.2"
        exported = pl.read_csv(self.download("download/filtered/csv/?" + query).content)
        archives = sorted(
            set(
                self.plate_map.filter(pl.col("cbkid").is_in(exported["cbkid"].to_list()))[
                    "archive_path"
                ]
            )
        )

        response = self.htmx(query)
        html = self.collapse_space(response.content.decode())

        self.assertEqual((exported.height, exported["cbkid"].n_unique()), (13, 8))
        self.assertIn("The 8 compounds in your selection sit on", html)
        self.assertEqual(self.links(response), [f"{BIA_ROOT}/Files/{path}" for path in archives])
        self.assertIn(
            "The 5 compounds in your selection sit on",
            self.collapse_space(self.htmx("morph_max=0.2").content.decode()),
        )

    def test_an_empty_selection_says_no_plates(self) -> None:
        """A filter no compound passes reaches no archive, and says so."""
        response = self.htmx("search=no-such-compound")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.links(response), [])
        self.assertContains(response, "No plates")

    def test_the_panel_sits_with_the_table_and_refreshes_after_each_swap(self) -> None:
        """The page carries the panel, reading the table's controls on every table swap."""
        html = self.client.get(self.page.url).content.decode()
        panel = re.search(r'<section id="drr-plate-manifest"[^>]*>', html).group(0)

        self.assertIn(f'hx-get="{self.page.url}plates/"', panel)
        self.assertIn("htmx:afterSwap from:#data-table-drr-compounds-content", panel)
        self.assertIn('hx-include="#data-table-drr-compounds-controls"', panel)
        self.assertLess(html.index("data-table-drr-compounds-content"), html.index(panel))
