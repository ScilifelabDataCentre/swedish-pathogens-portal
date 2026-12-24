"""CMS page for a single Drug Repurposing Resource (DRR) dataset."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import polars as pl
import structlog
from django.core.cache import cache
from django.db import models
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.utils.functional import cached_property
from wagtail.admin.panels import FieldPanel, MultiFieldPanel
from wagtail.blocks import StreamValue
from wagtail.contrib.routable_page.models import RoutablePageMixin, path
from wagtail.search import index

from cms.pages.dashboard import DashboardPage
from cms.services.data_table import get_table_context
from cms.services.file_downloads import resolve_file_in_directory, serve_file_from_directory
from dashboard_visualisation.drr import (
    DIPL_COLUMN,
    HIT_THRESHOLD,
    PCA_COLOURINGS,
    PCA_DEFAULT_COLOURING,
    PCA_FIGURE_HEIGHT,
    POPULATION_LABELS,
    ROW_VIEWS,
    SORT_OPTIONS,
    TABLE_HEADERS,
    artefact_dir,
    combine_pca_overlay,
    compound_label,
    filter_state,
    plate_manifest,
    select_rows,
    table_rows,
)
from dashboard_visualisation.utils import plot_html_from_json

if TYPE_CHECKING:
    from pathlib import Path

    from cms.snippets.drr_dataset_data import DrrDatasetData

LOGGER = structlog.get_logger(__name__)

# Everything outside this set is dropped from a download's filename. Compound
# ids are not restricted to it — control placeholders such as ``[stau]`` are
# legitimate ``cbkid`` values — so this sanitises the header only.
_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._-]")

# The compound-index columns the pickers label from. Precompute always writes
# ``cbkid`` and ``kind``; ``name`` and ``pert_iname`` are read when present rather
# than required: an index built without CBCS metadata has no ``name``, one built
# without the name lookup no ``pert_iname``, and the picker still has to offer
# every downloadable id.
# ``radar_key`` names the compound's per-compound radar on disk (FREYA-2636), and
# ``pca_key`` its overlay on the PCA (FREYA-3202).
_COMPOUND_OPTION_COLUMNS = ("cbkid", "name", "kind", "pert_iname", "radar_key", "pca_key")

# The radars, in page order, rendered by the page's own radar partial rather
# than placed as editorial PlotlyFigureBlocks, so the compound picker always
# sits beside the figure it swaps. Only ``radar_compound`` is precomputed as a
# per-compound set, so it is the one figure the figure-swap route serves.
_RADAR_FIGURES: tuple[dict[str, Any], ...] = (
    {
        "figure_id": "radar_compound",
        "alt_text": (
            "Radar chart of morphological feature groups, comparing treated wells "
            "with the infected DMSO baseline"
        ),
        "caption": "Pooled across every treated well until a compound is chosen.",
        "heading": "All treated compounds, pooled",
        "note": "This radar changes with the compound you choose.",
    },
    {
        "figure_id": "radar_infected",
        "alt_text": (
            "Radar chart of the morphological feature groups most changed by "
            "infection, comparing uninfected wells with the infected DMSO baseline"
        ),
        "caption": (
            "Uninfected wells read against the infected DMSO baseline the input is normalised to."
        ),
        "heading": "Reference: feature groups changed by infection",
        "note": "This radar is fixed: choosing a compound does not change it.",
    },
)
_COMPOUND_FIGURE_ID = "radar_compound"

# Drawn over each stored radar's layout at render time (FREYA-3078). A radar is a
# circle sized by the width its margins leave, so Plotly's default margins and a
# fixed height shrank it to a dot on a phone. The page's heading names the
# radar and its caption the population, so the stored title and the
# single-entry legend go. The partial's box is 4:3 rather than square: the
# circle is bounded by the width the label margins leave, so a square box
# only added empty bands above and below it.
_RADAR_LAYOUT: dict[str, Any] = {
    "title": {"text": ""},
    "showlegend": False,
    "margin": {"l": 64, "r": 64, "t": 20, "b": 20},
    "font": {"size": 10},
    "polar": {
        "bgcolor": "white",
        "angularaxis": {"gridcolor": "#e5e7eb", "linecolor": "#d1d5db"},
        "radialaxis": {
            "gridcolor": "#e5e7eb",
            "linecolor": "#d1d5db",
            "angle": 90,
            "tickangle": 90,
            "nticks": 4,
            "tickfont": {"size": 9},
        },
    },
}

# ``radar_compound`` once a reader has picked a compound: the default caption and
# heading describe the pooled view the swap replaces, and the alt text names the
# compound so a screen reader is told whose radar is shown (FREYA-3078).
_SWAPPED_RADAR_CAPTION = (
    "One compound's treated wells, doses pooled, read against the infected DMSO baseline."
)
_SWAPPED_RADAR_HEADING = "Chosen compound: {label}"
_SWAPPED_RADAR_ALT_TEXT = "{alt_text}, for {label}"
# The sentence the radar's live region announces after each swap.
_RADAR_STATUS = "Showing the radar for {shown}."
_POOLED_RADAR_SHOWN = "all treated compounds, pooled"

# Where the per-compound radar set lives inside the artefact directory.
_RADAR_SET_DIR = "figures/radar"

# The PCA, rendered by the page's own partial as the radars are, so its colour-by
# picker always sits above the figure it swaps (FREYA-3201). A PCA block left in
# ``content`` is not drawn, or the page would show two.
_PCA_FIGURE: dict[str, Any] = {
    "figure_id": "pca",
    "alt_text": (
        "Scatter plot of the first two principal components of the well-level "
        "morphological profiles"
    ),
    "height": PCA_FIGURE_HEIGHT,
}
# The colouring shown, named in the alt text and in the sentence the page's live
# region announces after each swap (FREYA-3205).
_PCA_COLOURED_ALT_TEXT = "{alt_text}, coloured by {colouring}"
_PCA_STATUS = "Showing the PCA coloured by {colouring}."
_PCA_OVERLAY_STATUS = "Showing the PCA coloured by {colouring}, with {label} drawn on top."

# The colourings in picker order: the key precompute writes, the picker's label,
# and the caption the figure carries in that colouring. The keys are
# ``PCA_COLOURINGS``; only the default lives in the snippet.
_PCA_COLOURING_CHOICES: tuple[tuple[str, str, str], ...] = (
    (
        PCA_DEFAULT_COLOURING,
        "Population",
        "Each point is one well, coloured by its population.",
    ),
    (
        "morphology",
        "Morphology score",
        "Treated wells coloured by their compound's morphology score at its best-scoring "
        "dose, as in the compound table.",
    ),
    (
        "moa",
        "Mechanism of action",
        "Treated wells coloured by their compound's broad mechanism of action: the eight "
        "largest groups, then the rest.",
    ),
)
_PCA_SET_DIR = "figures/pca"
# One compound's wells and dose line, drawn over the colouring shown (FREYA-3202),
# the sentence the chosen compound adds to that colouring's caption, and the
# clause it adds to the alt text, so a screen reader is told what was drawn.
_PCA_OVERLAY_DIR = "figures/pca/compound"
_PCA_OVERLAY_CAPTION = (
    "{label} is drawn on top: its wells, and a line through its per-dose centroids "
    "from the lowest dose to the highest."
)
_PCA_OVERLAY_ALT_TEXT = "{alt_text}, with the wells and dose line of {label} drawn on top"

# The compound table (FREYA-3011): its artefact, the id the shared data-table
# templates key their htmx targets on, and the page sizes offered. 629 rows is
# small enough to read whole on each request.
_TABLE_ARTEFACT = "table.parquet"
# Every tested dose, one row each (every-dose); without it the row switch is hidden.
_DOSES_ARTEFACT = "doses.parquet"
_TABLE_ID = "drr-compounds"
_TABLE_PER_PAGE = (25, 50, 100)
# The plate manifest (FREYA-2582): which compound sits on which plate archive.
_PLATES_ARTEFACT = "plates.parquet"

# Rendered radar and PCA HTML is cached like the shared figure block's, keyed on
# the data row's hash so a rebuild that changes a figure cannot serve the old one.
_FIGURE_CACHE_TIMEOUT_SECONDS = 60 * 60 * 24


class DrrDatasetPage(RoutablePageMixin, DashboardPage):
    """A Drug Repurposing Resource dataset page (dataset-as-page).

    Lives under the existing Dashboards index and subclasses
    :class:`~cms.pages.dashboard.DashboardPage` to reuse its card fields,
    related topics, keywords, table of contents, and the server-side Plotly
    render path, while sourcing figures and summary statistics from
    :class:`~cms.snippets.drr_dataset_data.DrrDatasetData` instead of
    ``DashboardData``. ``RoutablePageMixin`` serves the per-dataset feature
    downloads and the raw-image 302 link-out; the imagery itself stays with the
    upstream study and is never hosted or proxied here.

    Attributes:
        organism: Source organism label (defaults to SARS-CoV-2).
        cell_line: Cell line used in the screen (e.g. A549-ACE2).
        screen_type: Screen description (e.g. Validation Cell Painting).
        upstream_accession: Upstream repository accession (e.g. S-BIAD2580).
        upstream_bia_url: Upstream raw-image study URL; target of the 302 link-out.
    """

    template = "cms/pages/drr_dataset.html"
    parent_page_types = ["cms.DashboardIndexPage"]
    subpage_types: list[str] = []

    organism = models.CharField(max_length=255, default="SARS-CoV-2")
    cell_line = models.CharField(max_length=255, blank=True)
    screen_type = models.CharField(max_length=255, blank=True)
    upstream_accession = models.CharField(max_length=64, blank=True)
    upstream_bia_url = models.URLField(blank=True)

    search_fields = DashboardPage.search_fields + [
        index.SearchField("organism"),
        index.AutocompleteField("organism"),
        index.SearchField("cell_line"),
        index.AutocompleteField("cell_line"),
        index.SearchField("screen_type"),
        index.AutocompleteField("screen_type"),
    ]

    content_panels = [
        *DashboardPage.content_panels[:-1],
        MultiFieldPanel(
            [
                FieldPanel("organism"),
                FieldPanel("cell_line"),
                FieldPanel("screen_type"),
                FieldPanel("upstream_accession"),
                FieldPanel(
                    "upstream_bia_url",
                    help_text="Upstream raw-image study; target of the raw-image 302 link-out.",
                ),
            ],
            heading="Dataset metadata",
        ),
        DashboardPage.content_panels[-1],
    ]

    class Meta:
        """Meta options for the DrrDatasetPage model."""

        verbose_name = "DRR Dataset Page"

    @cached_property
    def dashboard_data(self) -> DrrDatasetData | None:
        """Return the DRR precomputed data row keyed by this page's slug."""
        from cms.snippets.drr_dataset_data import DrrDatasetData

        return DrrDatasetData.get_data(self.slug)

    @staticmethod
    def _population_counts(summary: dict[str, Any] | None) -> list[tuple[str, int]]:
        """Return the summary's per-population counts under their plain-language names.

        ``summary.json`` keys the counts by raw ``pert_type`` token, and keeps
        doing so; only the display is renamed (FREYA-3009). Precompute refuses a
        population with no name, so an unknown token here means a summary from
        elsewhere: it is shown as itself and logged rather than failing the page.
        """
        counts = (summary or {}).get("pert_type_counts") or {}
        rows = []
        for token, count in counts.items():
            label = POPULATION_LABELS.get(token)
            if label is None:
                LOGGER.warning("drr.summary.unnamed_population", pert_type=token)
                label = token
            rows.append((label, count))
        return rows

    def get_context(self, request: HttpRequest) -> dict[str, Any]:
        """Add the summary payload, the download URLs, the PCA, the radars and their pickers."""
        context = super().get_context(request)
        context["summary"] = getattr(self.dashboard_data, "summary", {})
        population_counts = self._population_counts(context["summary"])
        if population_counts:
            context["population_counts"] = population_counts

        download_urls = self._download_urls()
        if download_urls:
            context["download_urls"] = download_urls

        options = self._compound_options()

        # The download picker exists to submit to the per-compound slice, so it
        # is withheld unless that route can serve — otherwise every option 404s.
        if "compound_base" in download_urls and options:
            context["compounds"] = options

        context["drr_content"] = self._drr_content()

        figures = getattr(self.dashboard_data, "data", {}) or {}
        pca_json = figures.get(_PCA_FIGURE["figure_id"])
        if pca_json is not None:
            context["pca_figure"] = self._pca_figure(PCA_DEFAULT_COLOURING, pca_json)
            # A picker whose only option is the view already shown changes nothing.
            pca_options = self._pca_colouring_options()
            if len(pca_options) > 1:
                context["pca_colourings"] = pca_options
            # Only the compounds precompute wrote an overlay for, so no option 404s.
            pca_compounds = [option for option in options if option["pca_key"]]
            if pca_compounds:
                context["pca_compounds"] = pca_compounds
            if "pca_colourings" in context or pca_compounds:
                context["pca_url"] = (self.url or "") + self.reverse_subpage("pca_figure")
                context["pca_default_colouring"] = PCA_DEFAULT_COLOURING

        radar_figures = [
            self._radar_figure(settings, figures[settings["figure_id"]])
            for settings in _RADAR_FIGURES
            if figures.get(settings["figure_id"]) is not None
        ]
        if radar_figures:
            context["radar_figures"] = radar_figures

        # The radar picker is the other half of the download rule: it offers
        # only the compounds precompute wrote a radar for, so no option can 404
        # and no reader is shown a control that does nothing.
        # It also needs the figure it swaps to be on the page, or its target
        # would not exist and the swap would fail silently in the browser.
        radar_options = [option for option in options if option["radar_key"]]
        if radar_options and figures.get(_COMPOUND_FIGURE_ID) is not None:
            context["radar_compounds"] = radar_options
            context["radar_url"] = (self.url or "") + self.reverse_subpage("figure")
            context["radar_figure_id"] = _COMPOUND_FIGURE_ID

        compound_table = self._compound_table_context(request)
        if compound_table:
            context["compound_table"] = compound_table

        return context

    # ------------------------------------------------------------------ #
    # Compound table (FREYA-3011)                                        #
    # ------------------------------------------------------------------ #

    def _compound_table(self) -> pl.DataFrame | None:
        """Read the precomputed compound table, or ``None`` when there is none.

        A table precomputed before the DIPL column existed (FREYA-2540) gains it
        empty, so it renders "not reported" until the next precompute.
        """
        artefact = self._artefact_dir() / _TABLE_ARTEFACT
        if not artefact.is_file():
            return None
        frame = pl.read_parquet(artefact)
        if DIPL_COLUMN not in frame.columns:
            frame = frame.with_columns(pl.lit(None, dtype=pl.Float64).alias(DIPL_COLUMN))
        return frame

    def _dose_table(self) -> pl.DataFrame | None:
        """Read the precomputed dose rows, or ``None`` when this generation has none."""
        artefact = self._artefact_dir() / _DOSES_ARTEFACT
        if not artefact.is_file():
            return None
        return pl.read_parquet(artefact)

    def _compound_table_context(self, request: HttpRequest | None) -> dict[str, Any] | None:
        """Build the table's context: the shared table dict plus its controls' state.

        Filtering, search and sort all run in ``select_rows`` — the same call the
        CSV export makes — and only pagination is left to ``get_table_context``.
        Its own search then re-applies the same substring test to rows that
        already pass it, so the count it reports is the export's count.

        Args:
            request: The current request, or ``None`` outside a request cycle.

        Returns:
            The context, or ``None`` when no table has been precomputed.
        """
        frame = self._compound_table()
        if frame is None:
            return None
        params = request.GET if request else {}
        doses = self._dose_table()
        page_url = self.url or ""
        table = get_table_context(
            request,
            table_rows(select_rows(frame, params, doses)),
            TABLE_HEADERS,
            "",
            page_url + self.reverse_subpage("compound_table"),
            table_id=_TABLE_ID,
            per_page_default=_TABLE_PER_PAGE[0],
            per_page_options=_TABLE_PER_PAGE,
        )
        return {
            "t": table,
            "filters": filter_state(params),
            "sort_options": SORT_OPTIONS,
            "row_views": ROW_VIEWS if doses is not None else [],
            "hit_threshold": HIT_THRESHOLD,
            "n_rows": frame.height,
            "download_url": page_url + self.reverse_subpage("download_filtered_csv"),
        }

    @path("table/", name="compound_table")
    def compound_table(self, request: HttpRequest) -> HttpResponse:
        """Serve the compound table: its content partial to htmx, the page otherwise.

        Args:
            request: The incoming request; its query string carries the controls.

        Returns:
            HttpResponse: The swappable table body, or the whole page.

        Raises:
            Http404: If no table has been precomputed.
        """
        context = self._compound_table_context(request)
        if context is None:
            raise Http404("No compound table has been precomputed for this dataset")
        if getattr(request, "htmx", False):
            return render(request, "cms/components/data_table_content.html", {"t": context["t"]})
        return self.render(request)

    @path("download/filtered/csv/", name="download_filtered_csv")
    def download_filtered_csv(self, request: HttpRequest) -> HttpResponse:
        """Serve the rows the reader's current selection shows, as CSV.

        The selection is ``select_rows`` over the same query string the table
        reads, so the file carries exactly the rows the table counts.

        Args:
            request: The incoming request; its query string carries the controls.

        Returns:
            HttpResponse: The selected rows as a CSV attachment.

        Raises:
            Http404: If no table has been precomputed.
        """
        frame = self._compound_table()
        if frame is None:
            raise Http404("No compound table has been precomputed for this dataset")
        response = HttpResponse(
            select_rows(frame, request.GET, self._dose_table()).write_csv(),
            content_type="text/csv",
        )
        response["Content-Disposition"] = 'attachment; filename="compounds-filtered.csv"'
        return response

    # ------------------------------------------------------------------ #
    # Plate manifest (FREYA-2582)                                        #
    # ------------------------------------------------------------------ #

    def _plate_map(self) -> pl.DataFrame | None:
        """Read the precomputed compound-to-plate-archive map, or ``None`` when there is none."""
        artefact = self._artefact_dir() / _PLATES_ARTEFACT
        if not artefact.is_file():
            return None
        return pl.read_parquet(artefact)

    @path("plates/", name="plate_manifest")
    def plates(self, request: HttpRequest) -> HttpResponse:
        """Serve the plate archives the table's current selection sits on.

        The selection is ``select_rows`` over the table's own query string, so the
        manifest names the plates of exactly the rows the table and the filtered
        CSV carry. Links are built from the root precompute stored; nothing is
        requested upstream.

        Args:
            request: The incoming request; its query string carries the controls.

        Returns:
            HttpResponse: The manifest partial to htmx, the whole page otherwise.

        Raises:
            Http404: If no table or plate map has been precomputed, or no
                upstream root was stored.
        """
        summary = getattr(self.dashboard_data, "summary", None) or {}
        bia_root = (summary.get("plate_manifest") or {}).get("bia_root")
        plate_map = self._plate_map()
        frame = self._compound_table()
        if not bia_root or plate_map is None or frame is None:
            raise Http404("No plate manifest has been precomputed for this dataset")
        selected = select_rows(frame, request.GET, self._dose_table())
        manifest = {
            **plate_manifest(plate_map, selected["cbkid"], bia_root),
            "n_plates_deposited": plate_map["plate_stem"].n_unique(),
        }
        if getattr(request, "htmx", False):
            return render(
                request,
                "cms/pages/drr/partials/plate_manifest.html",
                {"plate_manifest": manifest},
            )
        return self.render(request, context_overrides={"plate_manifest": manifest})

    # ------------------------------------------------------------------ #
    # Downloads                                                          #
    # ------------------------------------------------------------------ #

    def _artefact_dir(self) -> Path:
        """Return this dataset's derived-artefact directory."""
        return artefact_dir(self.slug)

    def _download_urls(self) -> dict[str, str]:
        """Map each available download to its URL.

        Artefact presence is checked on disk, so a page created before
        ``drr_precompute`` has run advertises nothing instead of linking to a
        404. The raw-image link-out follows the same rule against a different
        precondition: it is not an artefact, so it depends only on the editorial
        upstream URL.

        Returns:
            dict[str, str]: Template keys mapped to URLs, empty when nothing has
                been precomputed and no upstream study is configured.
        """
        page_url = self.url or ""
        artefacts = self._artefact_dir()

        urls = {
            key: page_url + self.reverse_subpage(route_name)
            for key, filename, route_name in (
                ("csv", "features.csv", "download_features_csv"),
                ("parquet", "features.parquet", "download_features_parquet"),
            )
            if (artefacts / filename).is_file()
        }

        # The per-compound slice filters the Parquet table, so it is offered
        # whenever that exists, and the compound picker submits to it.
        if (artefacts / "features.parquet").is_file():
            urls["compound_base"] = page_url + self.reverse_subpage("download_compound")

        # The link-out needs no precompute — imagery is never an artefact of
        # ours — so it is offered as soon as an upstream study is set, and
        # withheld rather than advertised as a 404 when it is not.
        if self.upstream_bia_url:
            urls["raw_images"] = page_url + self.reverse_subpage("raw_images")

        return urls

    def _compound_options(self) -> list[dict[str, str]]:
        """List every precomputed compound as an option for the picker.

        Reads ``compounds.parquet``, the index precompute builds by grouping the
        feature table, so the option set is exactly the set of ``cbkid`` values
        the per-compound slice can serve: no option 404s and no compound is
        hidden behind one. Nothing is dropped — a compound the CBCS join left
        unannotated is labelled by its ``pert_iname`` when the name lookup names
        it and by its bare id when nothing does, and control placeholders keep
        theirs.

        Every unreadable index yields no options rather than an exception: this
        read happens on each page view, precompute writes the file in place, and
        the picker is an enhancement of a page whose header, figures and bulk
        downloads must survive a half-written or truncated generation. That is
        the same failure posture the figures already take.

        Returns:
            list[dict[str, str]]: ``cbkid`` / ``label`` / ``radar_key`` /
                ``pca_key`` records, compounds before controls and then by label;
                empty when no index is readable. ``radar_key`` is empty for a
                compound precompute wrote no radar for, and ``pca_key`` for one
                it wrote no PCA overlay for, which is what the radar and PCA
                pickers filter on.
        """
        index = self._artefact_dir() / "compounds.parquet"
        if not index.is_file():
            return []

        try:
            present = pl.scan_parquet(index).collect_schema().names()
            if "cbkid" not in present:
                LOGGER.warning("drr.compounds.index_has_no_cbkid", path=str(index))
                return []

            columns = [column for column in _COMPOUND_OPTION_COLUMNS if column in present]
            rows = pl.read_parquet(index, columns=columns).to_dicts()
        except (OSError, pl.exceptions.PolarsError) as error:
            LOGGER.warning("drr.compounds.index_unreadable", path=str(index), error=str(error))
            return []

        # A null id is dropped rather than labelled: it names no downloadable
        # compound, and mixing None into the sort key would raise instead.
        options = sorted(
            (
                (
                    row.get("kind") == "control",
                    self._compound_label(row),
                    row["cbkid"],
                    row.get("radar_key") or "",
                    row.get("pca_key") or "",
                )
                for row in rows
                if isinstance(row.get("cbkid"), str) and row["cbkid"].strip()
            ),
            key=lambda option: (option[0], option[1].casefold(), option[2]),
        )
        return [
            {"cbkid": cbkid, "label": label, "radar_key": radar_key, "pca_key": pca_key}
            for _, label, cbkid, radar_key, pca_key in options
        ]

    @staticmethod
    def _compound_label(row: dict[str, Any]) -> str:
        """Return one compound's picker label.

        Args:
            row: A ``compounds.parquet`` row: ``cbkid``, plus ``name``, ``kind``
                and ``pert_iname`` when the index carries them.

        Returns:
            str: ``<cbkid> (control)`` for a control id; otherwise
                ``<name> (<cbkid>)`` once the CBCS join annotated the compound,
                ``<pert_iname> (<cbkid>)`` when only the name lookup names it,
                and the bare ``cbkid`` when neither does. The rule is the
                precompute package's, so a swapped-in radar's title names the
                compound exactly as the control that asked for it does.
        """
        return compound_label(
            row["cbkid"],
            name=row.get("name"),
            kind=row.get("kind"),
            pert_iname=row.get("pert_iname"),
        )

    def _serve_artefact(self, request: HttpRequest, filename: str) -> FileResponse:
        """Serve one derived artefact from this dataset's directory.

        Args:
            request: The incoming request (unused; kept for route symmetry).
            filename: Name of the artefact inside ``media/drr/<slug>/``.

        Returns:
            FileResponse: The artefact as an attachment.

        Raises:
            Http404: If the artefact is missing or the path escapes the directory.
        """
        return serve_file_from_directory(self._artefact_dir(), filename)

    @staticmethod
    def _attachment_filename(cbkid: str) -> str:
        """Return a header-safe filename for a per-compound download.

        Args:
            cbkid: The compound id, which may be a control placeholder such as
                ``[stau]``.

        Returns:
            str: The sanitised ``<cbkid>.csv`` filename.
        """
        return f"{_UNSAFE_FILENAME_CHARS.sub('', cbkid) or 'compound'}.csv"

    # Wagtail serves page URLs through ``^((?:[\w\-]+/)*)$``, so no path segment
    # may contain a dot: the artefact format is a segment of its own rather than
    # a file extension, and the compound id travels as a query parameter (it can
    # be a bracketed control placeholder). Downloaded files still arrive named
    # ``features.csv`` / ``<cbkid>.csv`` via Content-Disposition.
    @path("download/features/csv/")
    def download_features_csv(self, request: HttpRequest) -> FileResponse:
        """Serve the whole feature table as CSV."""
        return self._serve_artefact(request, "features.csv")

    @path("download/features/parquet/")
    def download_features_parquet(self, request: HttpRequest) -> FileResponse:
        """Serve the whole feature table as Parquet."""
        return self._serve_artefact(request, "features.parquet")

    @path("download/compound/")
    def download_compound(self, request: HttpRequest) -> HttpResponse:
        """Serve one compound's rows, filtered out of the Parquet table on the fly.

        Args:
            request: The incoming request; ``?cbkid=`` names the compound.

        Returns:
            HttpResponse: The compound's rows as a CSV attachment.

        Raises:
            Http404: If no compound was named, nothing is precomputed, or no row
                carries that ``cbkid``.
        """
        cbkid = request.GET.get("cbkid", "").strip()
        if not cbkid:
            raise Http404("No compound requested")

        features = self._artefact_dir() / "features.parquet"
        if not features.is_file():
            raise Http404("No feature table has been precomputed for this dataset")

        frame = pl.scan_parquet(features).filter(pl.col("cbkid") == cbkid).collect()
        if frame.is_empty():
            raise Http404("No rows for this compound")

        response = HttpResponse(frame.write_csv(), content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{self._attachment_filename(cbkid)}"'
        )
        return response

    # ------------------------------------------------------------------ #
    # Figure swap                                                        #
    # ------------------------------------------------------------------ #

    def _cached_plot_html(
        self, cache_prefix: str, variant: str, figure_json: dict[str, Any], height: str
    ) -> str | None:
        """Render precomputed Plotly JSON to HTML, cached per data generation.

        Args:
            cache_prefix: The figure family's key prefix.
            variant: What distinguishes this render within the family, so one
                compound's or colouring's render is never served for another's.
            figure_json: The precomputed Plotly JSON.
            height: The rendered CSS height, which the HTML carries: pixels for
                the PCA, ``100%`` for a radar that fills its square box.

        Returns:
            str | None: The HTML, or ``None`` when the JSON does not render.
        """
        file_hash = getattr(self.dashboard_data, "source_file_hash", "") or ""
        cache_key = f"{cache_prefix}:{self.slug}:{variant}:{file_hash}:{height}"

        plot_html = cache.get(cache_key)
        if plot_html is None:
            plot_html = plot_html_from_json(figure_json, height=height, include_plotlyjs=False)
            if plot_html is not None:
                cache.set(cache_key, plot_html, _FIGURE_CACHE_TIMEOUT_SECONDS)
        return plot_html

    def _radar_figure(
        self, settings: dict[str, Any], figure_json: dict[str, Any], cbkid: str = ""
    ) -> dict[str, Any]:
        """Render one radar into the context its partial reads.

        Args:
            settings: The figure's entry in ``_RADAR_FIGURES``.
            figure_json: The precomputed Plotly JSON.
            cbkid: The compound a per-compound radar was read for; empty for the
                default views. It keys the cache, so one compound's render can
                never be served for another's.

        Returns:
            dict[str, Any]: ``settings`` plus the rendered ``plot_html`` and the
                ``caveat`` the payload carries about itself.
        """
        presented = {
            **figure_json,
            "layout": {**(figure_json.get("layout") or {}), **_RADAR_LAYOUT},
        }
        plot_html = self._cached_plot_html(
            "drr_radar_html", f"{settings['figure_id']}:{cbkid}", presented, "100%"
        )
        return {**settings, "plot_html": plot_html, "caveat": self._radar_caveat(figure_json)}

    def _pca_figure(
        self,
        colouring: str,
        figure_json: dict[str, Any],
        compound: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Render the PCA in one colouring, with or without a compound, into its partial's context.

        Args:
            colouring: One of ``PCA_COLOURINGS``.
            figure_json: That colouring's precomputed Plotly JSON, with the
                compound's overlay already drawn over it when one was chosen.
            compound: The chosen compound's picker option, or ``None``.

        Returns:
            dict[str, Any]: ``_PCA_FIGURE`` plus the caption, the rendered
                ``plot_html`` and the ``status`` sentence a swap announces, with
                the alt text naming the colouring and, when one was chosen, the
                compound. The caption is the colouring's, then the figure's size
                note, then the chosen compound's sentence, printed together
                above the plot (FREYA-3240). The colouring and the compound both
                key the cache, so no render is served for another colouring or
                compound.
        """
        label, caption = next(
            (label, text) for key, label, text in _PCA_COLOURING_CHOICES if key == colouring
        )
        named = label.lower()
        alt_text = _PCA_COLOURED_ALT_TEXT.format(alt_text=_PCA_FIGURE["alt_text"], colouring=named)
        status = _PCA_STATUS.format(colouring=named)
        size_note = self._pca_size_note(figure_json)
        if size_note:
            caption = f"{caption} {size_note}"
        cbkid = ""
        if compound is not None:
            cbkid = compound["cbkid"]
            caption = f"{caption} {_PCA_OVERLAY_CAPTION.format(label=compound['label'])}"
            alt_text = _PCA_OVERLAY_ALT_TEXT.format(alt_text=alt_text, label=compound["label"])
            status = _PCA_OVERLAY_STATUS.format(colouring=named, label=compound["label"])
        plot_html = self._cached_plot_html(
            "drr_pca_html", f"{colouring}:{cbkid}", figure_json, f"{_PCA_FIGURE['height']}px"
        )
        return {
            **_PCA_FIGURE,
            "alt_text": alt_text,
            "caption": caption,
            "status": status,
            "plot_html": plot_html,
        }

    @staticmethod
    def _pca_size_note(figure_json: dict[str, Any]) -> str:
        """Return the sentence on marker size precompute wrote into a PCA's ``layout.meta``.

        Args:
            figure_json: The precomputed Plotly JSON.

        Returns:
            str: The note, or an empty string for a figure that carries none, such
                as one precomputed before FREYA-3240 or a fit with no dosed well.
        """
        meta = figure_json.get("layout", {}).get("meta") or {}
        return str(meta.get("size_note", "")) if isinstance(meta, dict) else ""

    def _pca_colouring_options(self) -> list[dict[str, str]]:
        """List the PCA colourings precompute wrote, as options for the colour-by picker.

        The default is offered when the snippet holds it and every other
        colouring when its file is on disk, so no option can 404.

        Returns:
            list[dict[str, str]]: ``key`` / ``label`` pairs in picker order.
        """
        figures = getattr(self.dashboard_data, "data", {}) or {}
        pca_dir = self._artefact_dir() / _PCA_SET_DIR
        return [
            {"key": key, "label": label}
            for key, label, _ in _PCA_COLOURING_CHOICES
            if (
                figures.get(_PCA_FIGURE["figure_id"]) is not None
                if key == PCA_DEFAULT_COLOURING
                else (pca_dir / f"{key}.json").is_file()
            )
        ]

    def _pca_payload(self, colouring: str) -> dict[str, Any]:
        """Read the PCA in one colouring: the default from the snippet, the rest from disk.

        The colouring is checked against ``PCA_COLOURINGS`` before any path is
        built, so no request value reaches one, and the file then goes through
        the same traversal guard the downloads use.

        Args:
            colouring: The colouring from the query string.

        Returns:
            dict[str, Any]: The figure's Plotly JSON.

        Raises:
            Http404: If the colouring is unknown, or was not precomputed, or its
                artefact is unreadable.
        """
        if colouring not in PCA_COLOURINGS:
            raise Http404("No such PCA colouring")
        if colouring == PCA_DEFAULT_COLOURING:
            figures = getattr(self.dashboard_data, "data", {}) or {}
            payload = figures.get(_PCA_FIGURE["figure_id"])
            if payload is None:
                raise Http404("No PCA has been precomputed for this dataset")
            return payload

        artefact = resolve_file_in_directory(
            self._artefact_dir(), f"{_PCA_SET_DIR}/{colouring}.json"
        )
        try:
            return json.loads(artefact.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            LOGGER.warning("drr.figure.unreadable_pca", path=str(artefact), error=str(error))
            raise Http404("PCA colouring is not readable") from error

    def _pca_overlay(self, cbkid: str) -> tuple[dict[str, str], dict[str, Any]]:
        """Read one compound's PCA overlay from disk, with the picker option that names it.

        The filename is the key precompute derived and recorded on the compound
        index as ``pca_key``; the request's ``cbkid`` only ever looks that key up,
        so no request value reaches a path. The lookup then goes through the same
        traversal guard the downloads use.

        Args:
            cbkid: The compound id from the query string.

        Returns:
            tuple[dict[str, str], dict[str, Any]]: The compound's picker option and
                its overlay, whose ``data`` holds the traces to draw on top.

        Raises:
            Http404: If the index is missing or unreadable, the compound has no
                overlay, or the artefact is not on disk or not an overlay.
        """
        match = next(
            (option for option in self._compound_options() if option["cbkid"] == cbkid),
            None,
        )
        if match is None or not match["pca_key"]:
            raise Http404("No PCA overlay has been precomputed for this compound")

        artefact = resolve_file_in_directory(
            self._artefact_dir(), f"{_PCA_OVERLAY_DIR}/{match['pca_key']}.json"
        )
        try:
            overlay = json.loads(artefact.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            LOGGER.warning(
                "drr.figure.unreadable_pca_overlay", path=str(artefact), error=str(error)
            )
            raise Http404("PCA overlay is not readable") from error
        if not isinstance(overlay, dict) or not isinstance(overlay.get("data"), list):
            LOGGER.warning("drr.figure.malformed_pca_overlay", path=str(artefact))
            raise Http404("PCA overlay is not readable")
        return match, overlay

    def _drr_content(self) -> StreamValue:
        """Return the editorial stream without any PCA block, which the page draws itself."""
        return StreamValue(
            self.content.stream_block,
            [
                (child.block_type, child.value, child.id)
                for child in self.content
                if not (
                    child.block_type == "plotly_figure"
                    and child.value.get("figure_id") == _PCA_FIGURE["figure_id"]
                )
            ],
        )

    @path("pca/", name="pca_figure")
    def pca_figure(self, request: HttpRequest) -> HttpResponse:
        """Serve the PCA in one colouring, optionally with one compound drawn on top.

        The response goes through the same partial the page renders, so the
        swapped figure carries the same id and alt text, and repeated swaps keep
        working; beside it, an out-of-band update gives the page's live region
        the view now shown. A chosen compound's overlay is drawn over the
        colouring here, on the server, so any colouring combines with any
        compound.

        Args:
            request: The incoming request; ``?colour=`` names the colouring and
                the optional ``?cbkid=`` the compound. The id travels in the query
                string because control ids such as ``[stau]`` cannot sit in a
                path segment.

        Returns:
            HttpResponse: The PCA partial and the live region's update.

        Raises:
            Http404: If the colouring is unknown or was not precomputed, or the
                compound has no readable overlay. The page then keeps the PCA it
                already rendered.
        """
        colouring = request.GET.get("colour", "").strip()
        figure_json = self._pca_payload(colouring)
        compound = None
        cbkid = request.GET.get("cbkid", "").strip()
        if cbkid:
            compound, overlay = self._pca_overlay(cbkid)
            figure_json = combine_pca_overlay(figure_json, overlay)
        return render(
            request,
            "cms/pages/drr/partials/pca_swap.html",
            {"figure": self._pca_figure(colouring, figure_json, compound)},
        )

    @staticmethod
    def _radar_caveat(figure_json: dict[str, Any]) -> str:
        """Return the basis caveat precompute wrote into a radar's ``layout.meta``.

        It is rendered as page text beneath the chart rather than as a Plotly
        annotation, because annotation text does not wrap and a sentence this
        long is clipped at the plot's edge on a narrow viewport.

        Args:
            figure_json: The precomputed Plotly JSON.

        Returns:
            str: The caveat, or an empty string when the figure declares none.
        """
        meta = figure_json.get("layout", {}).get("meta") or {}
        return str(meta.get("caveat", "")) if isinstance(meta, dict) else ""

    def _radar_payload(self, cbkid: str) -> tuple[dict[str, str], dict[str, Any]]:
        """Read one compound's precomputed radar from disk.

        The filename is the key precompute derived and recorded on the compound
        index; the request's ``cbkid`` only ever looks that key up, so no
        request value reaches a path. The lookup then goes through the same
        traversal guard the downloads use.

        Args:
            cbkid: The compound id from the query string.

        Returns:
            tuple[dict[str, str], dict[str, Any]]: The compound's picker option,
                whose label names it, and the figure's Plotly JSON.

        Raises:
            Http404: If the index is missing or unreadable, the compound has no
                radar, or the artefact is not on disk.
        """
        match = next(
            (option for option in self._compound_options() if option["cbkid"] == cbkid),
            None,
        )
        if match is None or not match["radar_key"]:
            raise Http404("No radar has been precomputed for this compound")

        artefact = resolve_file_in_directory(
            self._artefact_dir(), f"{_RADAR_SET_DIR}/{match['radar_key']}.json"
        )
        try:
            return match, json.loads(artefact.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            LOGGER.warning("drr.figure.unreadable_radar", path=str(artefact), error=str(error))
            raise Http404("Radar artefact is not readable") from error

    @path("figure/")
    def figure(self, request: HttpRequest) -> HttpResponse:
        """Serve the compound radar as a server-rendered partial for an htmx swap.

        The ``cbkid`` only ever looks up the key precompute recorded on the
        compound index, so no request value reaches a path. It travels in the
        query string because control ids such as ``[stau]`` cannot sit in a
        path segment. No ``cbkid`` asks for the pooled default the page opens
        on, which is the picker's first option, so a reader can always go back
        to it (FREYA-3078). The response goes through the same partial the page
        renders, so the swapped figure carries the same id and caveat, and
        repeated swaps keep working; an out-of-band update to the page's live
        region announces the radar now shown.

        Args:
            request: The incoming request; ``?cbkid=`` names the compound.

        Returns:
            HttpResponse: The radar partial and the live region's new text.

        Raises:
            Http404: If the compound has no radar, or no compound was named and
                no pooled radar was precomputed. The page then keeps the radar
                it already rendered.
        """
        cbkid = request.GET.get("cbkid", "").strip()
        settings = next(
            figure for figure in _RADAR_FIGURES if figure["figure_id"] == _COMPOUND_FIGURE_ID
        )
        if cbkid:
            compound, payload = self._radar_payload(cbkid)
            label = compound["label"]
            settings = {
                **settings,
                "alt_text": _SWAPPED_RADAR_ALT_TEXT.format(
                    alt_text=settings["alt_text"], label=label
                ),
                "caption": _SWAPPED_RADAR_CAPTION,
                "heading": _SWAPPED_RADAR_HEADING.format(label=label),
            }
            status = _RADAR_STATUS.format(shown=label)
        else:
            payload = (getattr(self.dashboard_data, "data", {}) or {}).get(_COMPOUND_FIGURE_ID)
            if payload is None:
                raise Http404("No pooled radar has been precomputed for this dataset")
            status = _RADAR_STATUS.format(shown=_POOLED_RADAR_SHOWN)

        return render(
            request,
            "cms/pages/drr/partials/radar_swap.html",
            {"figure": self._radar_figure(settings, payload, cbkid), "status": status},
        )

    @path("raw-images/")
    def raw_images(self, request: HttpRequest) -> HttpResponseRedirect:
        """Redirect to the upstream raw-image study for this screen.

        Raw imagery stays upstream: one plate is a ~228 GiB archive, so the
        portal links out (HTTP 302) instead of streaming or proxying a single
        byte of it.

        Args:
            request: The incoming request (unused; kept for route symmetry).

        Returns:
            HttpResponseRedirect: A 302 to this dataset's upstream study.

        Raises:
            Http404: If this dataset has no upstream study configured.
        """
        if not self.upstream_bia_url:
            raise Http404("No upstream image study configured")

        return HttpResponseRedirect(self.upstream_bia_url)
