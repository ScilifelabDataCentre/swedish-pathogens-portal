"""Drug Repurposing Resource (DRR) precompute logic.

This subpackage turns the Spjuth team's Cell Painting feature table plus its
CBCS compound metadata into the derived artefacts a ``DrrDatasetPage`` serves:
a compound index, summary statistics, and server-side Plotly figures. It is
driven offline by the ``drr_precompute`` management command (FREYA-2556), never
at request time, and mirrors the ``liver_resource`` viz-subpackage layout.
"""

from .artefacts import artefact_dir
from .channels import Channel, channel_map, figure_feature_columns, present_channels
from .compounds import (
    build_compound_index,
    build_name_lookup,
    compound_label,
    name_lookup_report,
    normalize_cbkid,
    reconciliation_report,
)
from .figures import (
    FIGURE_CLIP_BOUND,
    NEAR_EMPTY_NUCLEI_THRESHOLD,
    PCA_COLOURINGS,
    PCA_DEFAULT_COLOURING,
    PCA_FIGURE_HEIGHT,
    SNIPPET_FIGURE_BYTE_CEILING,
    FigureBundle,
    build_all_figures,
    build_figure_bundle,
    clip_figure_values,
    clip_report,
    combine_pca_overlay,
    figure_basis_token,
    oversized_figures,
    pca_fit_report,
)
from .loader import FeatureTable, load_compound_names, load_feature_table, load_metadata
from .plates import (
    EXCLUDED_PLATES,
    exclude_plates,
    excluded_plates,
    load_plate_metadata,
    plate_basis_report,
    plate_basis_token,
    unresolved_rows,
)
from .radar import (
    POPULATION_LABELS,
    POPULATION_LEGEND_TITLE,
    RadarAxis,
    artefact_key,
    build_ring,
    population_label,
    require_populations,
)
from .summary import build_summary
from .table import (
    DIPL_COLUMN,
    HIT_THRESHOLD,
    NOT_REPORTED,
    SORT_OPTIONS,
    TABLE_HEADERS,
    build_compound_table,
    filter_state,
    load_table_s8,
    load_table_s9,
    reduce_to_compounds,
    select_rows,
    table_rows,
    tested_doses,
    treated_ids,
)

__all__ = [
    "DIPL_COLUMN",
    "EXCLUDED_PLATES",
    "FIGURE_CLIP_BOUND",
    "HIT_THRESHOLD",
    "NEAR_EMPTY_NUCLEI_THRESHOLD",
    "NOT_REPORTED",
    "PCA_COLOURINGS",
    "PCA_DEFAULT_COLOURING",
    "PCA_FIGURE_HEIGHT",
    "POPULATION_LABELS",
    "POPULATION_LEGEND_TITLE",
    "SNIPPET_FIGURE_BYTE_CEILING",
    "SORT_OPTIONS",
    "TABLE_HEADERS",
    "Channel",
    "FeatureTable",
    "FigureBundle",
    "RadarAxis",
    "artefact_dir",
    "artefact_key",
    "build_all_figures",
    "build_compound_index",
    "build_compound_table",
    "build_figure_bundle",
    "build_name_lookup",
    "build_ring",
    "build_summary",
    "channel_map",
    "clip_figure_values",
    "clip_report",
    "combine_pca_overlay",
    "compound_label",
    "exclude_plates",
    "excluded_plates",
    "figure_basis_token",
    "figure_feature_columns",
    "filter_state",
    "load_compound_names",
    "load_feature_table",
    "load_metadata",
    "load_plate_metadata",
    "load_table_s8",
    "load_table_s9",
    "name_lookup_report",
    "normalize_cbkid",
    "oversized_figures",
    "pca_fit_report",
    "plate_basis_report",
    "plate_basis_token",
    "population_label",
    "present_channels",
    "reconciliation_report",
    "reduce_to_compounds",
    "require_populations",
    "select_rows",
    "table_rows",
    "tested_doses",
    "treated_ids",
    "unresolved_rows",
]
