"""The compound table for a DRR dataset, from the paper's Tables S8 and S9.

The room asked for one row per compound carrying its summary scores. For the
A549-ACE2 validation screen the only per-compound scores are in Table S8 of Asp
et al. (iScience 29, 116673, CC BY 4.0): a morphology score, an infection rate
and a cell count, each measured at about four doses. A compound row needs one
value, so each compound shows **the dose with its highest morphology score**,
and the infection rate and cell count measured at that same dose: a row's
numbers always describe one measured condition, and the cell count keeps a low
infection rate at a toxic dose from reading as protection. A tie takes the lower
dose. The reasoning, and what would change it, is recorded in the DRR packet
``version-one-scope`` §11 (FREYA-3011).

Scores join on name **and** dose (FREYA-2540): a compound only takes S8 rows at
doses it was itself measured at, so two ids sharing a name never borrow each
other's doses. S8 prints two doses rounded — its 1 and 3 µM are the measured
0.833333 and 3.333333 — so those are mapped, and every dose is compared after
rounding to 3 dp. The table shows the measured dose. Table S9 adds the 24 h
drug-induced phospholipidosis (DIPL) at the row's own dose, the higher value
where S9 repeats a (name, dose) pair, and "not reported" where it has none.

Rows are the published table's treated compounds, read from ``pert_type`` rather
than from the shape of the id: a prefixless id can be a treatment and a
CBCS-shaped id can hold only controls. Compounds outside Table S8 keep their row
and show "not reported" — never a zero. Which unscored compounds a page publishes
at all is the screen's compound basis (``publication.py``).

The workbook itself is never copied into media; precompute writes the derived
``table.parquet`` and the page reads that. Beside it, ``doses.parquet`` gives each
measured dose its own row by the same join, for a reader who wants every tested
dose (every-dose). One selection function serves the page, its CSV export and the
plate manifest, and it alone reads the row switch, so they can never disagree
about which rows a filter selects.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import polars as pl
from django.utils.html import strip_tags

from .compounds import compound_name
from .figures import DOSE_COLUMN

# Table S8's own headers, mapped to ours. Its legend columns are ignored.
S8_COLUMNS: dict[str, str] = {
    "Compound_name": "compound_name",
    "Concentration (uM)": "dose_um",
    "morphology_score": "morphology_score",
    "Cell count (%)": "cell_count_pct",
    "Infection rate (%)": "infection_rate_pct",
}
_NUMERIC_COLUMNS = ["dose_um", "morphology_score", "cell_count_pct", "infection_rate_pct"]

# Table S9's %DIPL sheet: only the 24 h readout is published; 48 h, 72 h and the
# cell counts are not.
S9_SHEET = "%DIPL"
S9_COLUMNS: dict[str, str] = {
    "Compound_name": "compound_name",
    "concentration (uM)": "dose_um",
    "24h DIPL (%)": "dipl_24h_pct",
}

DIPL_COLUMN = "dipl_24h_pct"

# S8 prints these measured doses rounded; S9 and the feature table do not.
S8_DOSE_MAP: dict[float, float] = {1.0: 0.833333, 3.0: 3.333333}
DOSE_DECIMALS = 3

# Table S8's legend prints the hit threshold as ">0.5 morphology score": exclusive.
HIT_THRESHOLD = 0.5

NOT_REPORTED = "not reported"

TABLE_COLUMNS: list[str] = [
    "cbkid",
    "name",
    "dose_um",
    "broad_moa",
    "broad_target",
    "morphology_score",
    "infection_rate_pct",
    "cell_count_pct",
    DIPL_COLUMN,
]

TABLE_HEADERS: list[str] = [
    "Compound id",
    "Name",
    "Dose (µM)",
    "Mechanism (broad MoA)",
    "Target",
    "Morphology score",
    "Infection rate (%)",
    "Cell count (%)",
    "24 h DIPL (%)",
]

_DISPLAY_NUMERIC_COLUMNS = {*_NUMERIC_COLUMNS, DIPL_COLUMN}

# Sort keys a reader may choose; a leading "-" sorts descending.
SORT_OPTIONS: list[tuple[str, str]] = [
    ("-morphology_score", "Morphology score, highest first"),
    ("morphology_score", "Morphology score, lowest first"),
    ("infection_rate_pct", "Infection rate, lowest first"),
    ("-infection_rate_pct", "Infection rate, highest first"),
    ("-cell_count_pct", "Cell count, highest first"),
    ("cell_count_pct", "Cell count, lowest first"),
    (DIPL_COLUMN, "24 h DIPL, lowest first"),
    (f"-{DIPL_COLUMN}", "24 h DIPL, highest first"),
    ("compound", "Compound, then dose"),
]
DEFAULT_SORT = "-morphology_score"
# Not a column: each compound's rows together, by id, lowest dose first.
COMPOUND_SORT = "compound"

# The row switch (every-dose): query parameter, then its choices in control
# order. Anything but EVERY_DOSE is the default, one row per compound.
ROWS_PARAMETER = "doses"
BEST_DOSE = "best"
EVERY_DOSE = "all"
ROW_VIEWS: list[tuple[str, str]] = [
    (BEST_DOSE, "One row per compound, at its best dose"),
    (EVERY_DOSE, "Every tested dose"),
]

# Range filters: query parameter -> (column, lower bound?).
RANGE_FILTERS: dict[str, tuple[str, bool]] = {
    "morph_min": ("morphology_score", True),
    "morph_max": ("morphology_score", False),
    "inf_min": ("infection_rate_pct", True),
    "inf_max": ("infection_rate_pct", False),
    "dipl_min": (DIPL_COLUMN, True),
    "dipl_max": (DIPL_COLUMN, False),
}


def load_table_s8(path: Path) -> pl.DataFrame:
    """Load Table S8's measured columns, with every value numeric.

    The sheet stores doses as text (``'0.008'``, ``'1'``), so each numeric column
    is cast here, and a value that is not a number — or a blank — stops the run
    rather than becoming a silent null.

    Args:
        path: Path to the supplementary workbook ``…-mmc9.xlsx``.

    Returns:
        One row per sheet row, with ``compound_name`` and four float columns.

    Raises:
        ValueError: If a required column is missing or holds a non-numeric value.
    """
    return _read_sheet(path, "Table S8", S8_COLUMNS, numeric=_NUMERIC_COLUMNS)


def load_table_s9(path: Path) -> pl.DataFrame:
    """Load Table S9's 24 h DIPL readout from its ``%DIPL`` sheet.

    Doses are stored unrounded (``0.833333333``). A blank DIPL cell is a well the
    study excluded for toxicity, so it stays as a null; any other value that is
    not a number stops the run, as does a blank name or dose.

    Args:
        path: Path to the supplementary workbook ``…-mmc10.xlsx``.

    Returns:
        One row per sheet row: ``compound_name``, ``dose_um`` and ``dipl_24h_pct``.

    Raises:
        ValueError: If a required column is missing or holds a non-numeric value.
    """
    return _read_sheet(
        path,
        "Table S9",
        S9_COLUMNS,
        numeric=["dose_um", DIPL_COLUMN],
        nullable={DIPL_COLUMN},
        sheet=S9_SHEET,
    )


def _read_sheet(
    path: Path,
    label: str,
    columns: dict[str, str],
    *,
    numeric: list[str],
    nullable: set[str] | None = None,
    sheet: str | None = None,
) -> pl.DataFrame:
    """Read a supplementary table's named columns, names stripped, numbers cast.

    Args:
        path: The workbook.
        label: The table's name, for error messages.
        columns: Its headers, mapped to ours.
        numeric: Our columns that must hold numbers.
        nullable: Numeric columns where a blank cell is a null rather than an error.
        sheet: The sheet to read; the first when omitted.

    Returns:
        The renamed columns, without rows that have no compound name.

    Raises:
        ValueError: If a required column is missing or holds a non-numeric value.
    """
    # Every cell is read as text and cast here: left to infer, the reader would
    # type a column from its first rows and turn a later "n/a" into a silent null.
    options: dict[str, Any] = {"sheet_name": sheet} if sheet else {}
    raw = pl.read_excel(path, engine="calamine", read_options={"dtypes": "string"}, **options)
    missing = [column for column in columns if column not in raw.columns]
    if missing:
        raise ValueError(
            f"{label} is missing the required column(s) {missing}. Found: {raw.columns[:8]}."
        )
    frame = (
        raw.select([pl.col(source).alias(target) for source, target in columns.items()])
        .with_columns(pl.all().str.strip_chars().replace("", None))
        .filter(pl.col("compound_name").is_not_null())
    )
    for column in numeric:
        text = frame[column]
        parsed = text.cast(pl.Float64, strict=False)
        allowed = text.null_count() if column in (nullable or set()) else 0
        if parsed.null_count() > allowed:
            raise ValueError(f"{label} column '{column}' holds a value that is not a number.")
        frame = frame.with_columns(parsed.alias(column))
    return frame


def tested_doses(features: pl.DataFrame) -> pl.DataFrame:
    """Return the doses each treated compound was measured at.

    Args:
        features: The published feature frame, after any plate exclusion; needs
            ``cbkid``, ``pert_type`` and ``cmpd_conc``.

    Returns:
        One row per distinct ``(cbkid, dose_um)``, sorted; a missing dose is dropped.
    """
    return (
        features.filter(pl.col("pert_type") == "trt")
        .select(pl.col("cbkid"), pl.col(DOSE_COLUMN).cast(pl.Float64).alias("dose_um"))
        .drop_nulls()
        .unique()
        .sort(["cbkid", "dose_um"])
    )


def reduce_to_compounds(s8: pl.DataFrame, by: str = "compound_name") -> pl.DataFrame:
    """Reduce scored rows to one per compound: its best-morphology dose.

    Duplicated ``(name, dose)`` rows simply take part in the max, so they never
    add rows. A tie on the score takes the lower dose.

    Args:
        s8: The loaded sheet, from ``load_table_s8``, or its rows joined to ids.
        by: The column naming a compound.

    Returns:
        One row per ``by`` value, sorted by it.
    """
    return (
        s8.sort(
            [by, "morphology_score", "dose_um"], descending=[False, True, False], nulls_last=True
        )
        .group_by(by, maintain_order=True)
        .first()
    )


def _dose_key(column: pl.Expr) -> pl.Expr:
    """Key a dose by its value rounded to ``DOSE_DECIMALS``, as an integer."""
    return (column * 10**DOSE_DECIMALS).round(0).cast(pl.Int64)


def treated_ids(features: pl.DataFrame) -> list[str]:
    """Return the ids with at least one treated row in the published table.

    Args:
        features: The published feature frame, after any plate exclusion; needs
            ``cbkid`` and ``pert_type``.

    Returns:
        The treated ``cbkid`` values, sorted.
    """
    return sorted(
        features.filter(pl.col("pert_type") == "trt")["cbkid"].unique().drop_nulls().to_list()
    )


def _match_name(
    candidates: tuple[str | None, str | None],
    exact: set[str],
    folded: dict[str, str],
) -> str | None:
    """Return the Table S8 name a compound matches, trying each key in order."""
    pert_iname, name = candidates
    if pert_iname and pert_iname in exact:
        return pert_iname
    if pert_iname and pert_iname.casefold() in folded:
        return folded[pert_iname.casefold()]
    if name and name.casefold() in folded:
        return folded[name.casefold()]
    return None


def build_compound_table(
    compound_index: pl.DataFrame,
    treated: list[str],
    s8: pl.DataFrame,
    doses: pl.DataFrame,
    s9: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Join each treated compound to its Table S8 scores by name and dose.

    Names are matched on the exact ``pert_iname`` first, then on it case-folded,
    then on the index's CBCS ``name`` case-folded. A compound then takes only the
    S8 rows at doses it was measured at — S8's rounded 1 and 3 µM mapped back to
    0.833333 and 3.333333, every dose compared at 3 dp — and of those its
    best-morphology dose. Two ids may share one S8 name; each scores at its own
    doses only, and the name is reported. An id whose name matches but none of
    whose doses does stays unscored, and is reported too.

    DIPL comes from Table S9 at the row's chosen dose, the higher value where S9
    repeats the pair; without S9, or without a value there, it is null.

    The table's ``name`` is what the reader is shown, by the rule every compound
    label uses (``compound_name``): the CBCS name, or ``pert_iname`` when that is
    missing or blank, else null. No other column takes the fallback.

    Args:
        compound_index: The index precompute builds (``compounds.parquet``).
        treated: The treated ids, from ``treated_ids``.
        s8: Table S8, from ``load_table_s8``.
        doses: The measured doses, from ``tested_doses``.
        s9: Table S9, from ``load_table_s9``, or ``None``.

    Returns:
        The table (``TABLE_COLUMNS``, sorted by ``cbkid``) and a JSON-serialisable
        report: ``n_rows``, ``n_scored``, ``n_dipl``, ``unmatched_names``,
        ``shared_names`` and ``name_but_not_dose`` (ids).
    """
    index = _matched_index(compound_index, treated, s8)
    scored = reduce_to_compounds(
        index.select("cbkid", "compound_name")
        .join(doses.select("cbkid", "dose_um"), on="cbkid")
        .with_columns(_dose_key(pl.col("dose_um")).alias("dose_key"))
        .join(_keyed_s8(s8), on=["compound_name", "dose_key"]),
        by="cbkid",
    ).select("cbkid", "dose_um", "dose_key", *_NUMERIC_COLUMNS[1:])

    table = (
        index.join(scored, on="cbkid", how="left")
        .join(_dipl_by_dose(s9), on=["compound_name", "dose_key"], how="left")
        .select(TABLE_COLUMNS)
        .sort("cbkid")
    )

    names = s8["compound_name"].unique().to_list()
    used = Counter(index["compound_name"].drop_nulls().to_list())
    report = {
        "n_rows": table.height,
        "n_scored": table.filter(pl.col("morphology_score").is_not_null()).height,
        "n_dipl": table.filter(pl.col(DIPL_COLUMN).is_not_null()).height,
        "unmatched_names": sorted(set(names) - set(used)),
        "shared_names": sorted(name for name, count in used.items() if count > 1),
        "name_but_not_dose": sorted(
            set(index.filter(pl.col("compound_name").is_not_null())["cbkid"]) - set(scored["cbkid"])
        ),
    }
    return table, report


def _matched_index(
    compound_index: pl.DataFrame, treated: list[str], s8: pl.DataFrame
) -> pl.DataFrame:
    """Return the treated rows of the index with their Table S8 name and display name.

    Adds ``compound_name``, the S8 name each id matches (``_match_name``) or
    null, and replaces ``name`` with the label every compound uses
    (``compound_name``). Index columns precompute may not have written are null.
    """
    index = compound_index.with_columns(
        [
            pl.lit(None, dtype=pl.String).alias(column)
            for column in ("name", "broad_moa", "broad_target", "pert_iname")
            if column not in compound_index.columns
        ]
    ).filter(pl.col("cbkid").is_in(treated))

    names = s8["compound_name"].unique(maintain_order=True).to_list()
    exact = set(names)
    folded: dict[str, str] = {}
    for name in names:
        folded.setdefault(name.casefold(), name)

    rows = index.select("pert_iname", "name").rows(named=True)
    return index.with_columns(
        pl.Series(
            "compound_name",
            [_match_name((row["pert_iname"], row["name"]), exact, folded) for row in rows],
            dtype=pl.String,
        ),
        pl.Series(
            "name", [compound_name(row["name"], row["pert_iname"]) for row in rows], dtype=pl.String
        ),
    )


def _keyed_s8(s8: pl.DataFrame) -> pl.DataFrame:
    """Key Table S8 by its measured dose: the rounded 1 and 3 µM mapped back, then 3 dp."""
    return s8.with_columns(
        _dose_key(pl.col("dose_um").replace(S8_DOSE_MAP)).alias("dose_key")
    ).drop("dose_um")


def _dipl_by_dose(s9: pl.DataFrame | None) -> pl.DataFrame:
    """Return Table S9's DIPL per (name, dose key), the higher where a pair repeats."""
    if s9 is None:
        return pl.DataFrame(
            schema={"compound_name": pl.String, "dose_key": pl.Int64, DIPL_COLUMN: pl.Float64}
        )
    return s9.group_by("compound_name", _dose_key(pl.col("dose_um")).alias("dose_key")).agg(
        pl.col(DIPL_COLUMN).max()
    )


def build_dose_table(
    compound_index: pl.DataFrame,
    treated: list[str],
    s8: pl.DataFrame,
    doses: pl.DataFrame,
    s9: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Give every measured dose of each treated compound its own row (every-dose).

    The join is ``build_compound_table``'s: the same name matching, the same
    rounded dose key, and DIPL at the row's own dose. Where Table S8 repeats a
    (name, dose) pair, the row with the highest morphology score is kept — the
    rule the best-dose row follows — so each compound's best row here is its
    row in the compound table. A dose S8 did not score keeps its row with null
    scores, and a compound with no measured dose keeps one row with a null dose,
    so the two views always hold the same compounds.

    Args:
        compound_index: The index precompute builds (``compounds.parquet``).
        treated: The treated ids, from ``treated_ids``.
        s8: Table S8, from ``load_table_s8``.
        doses: The measured doses, from ``tested_doses``.
        s9: Table S9, from ``load_table_s9``, or ``None``.

    Returns:
        The rows (``TABLE_COLUMNS``, sorted by ``cbkid`` then dose) and a
        JSON-serialisable report: ``n_rows``, ``n_compounds``, ``n_scored``,
        ``n_dipl`` and ``repeated_pairs``, each S8 name whose (name, dose) pair
        repeats at a measured dose mapped to how many doses repeat.
    """
    index = _matched_index(compound_index, treated, s8)
    measured = index.join(doses.select("cbkid", "dose_um"), on="cbkid", how="left").with_columns(
        _dose_key(pl.col("dose_um")).alias("dose_key")
    )
    joined = measured.select("cbkid", "compound_name", "dose_key").join(
        _keyed_s8(s8), on=["compound_name", "dose_key"]
    )
    scores = (
        joined.sort(
            ["cbkid", "dose_key", "morphology_score"],
            descending=[False, False, True],
            nulls_last=True,
            maintain_order=True,
        )
        .group_by("cbkid", "dose_key", maintain_order=True)
        .first()
        .drop("compound_name")
    )
    table = (
        measured.join(scores, on=["cbkid", "dose_key"], how="left")
        .join(_dipl_by_dose(s9), on=["compound_name", "dose_key"], how="left")
        .select(TABLE_COLUMNS)
        .sort(["cbkid", "dose_um"], nulls_last=True)
    )

    repeats = (
        joined.group_by("cbkid", "compound_name", "dose_key")
        .len()
        .filter(pl.col("len") > 1)
        .unique(["compound_name", "dose_key"])
        .group_by("compound_name")
        .len()
        .sort("compound_name")
    )
    report = {
        "n_rows": table.height,
        "n_compounds": table["cbkid"].n_unique(),
        "n_scored": table.filter(pl.col("morphology_score").is_not_null()).height,
        "n_dipl": table.filter(pl.col(DIPL_COLUMN).is_not_null()).height,
        "repeated_pairs": dict(repeats.iter_rows()),
    }
    return table, report


def _number(value: object) -> float | None:
    """Parse a query value as a finite float, or ``None`` if it is not one."""
    try:
        number = float(str(value).strip())
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None


def _cell(value: object) -> str:
    """Render one score cell; a missing value is said in words."""
    if value is None:
        return NOT_REPORTED
    return f"{value:g}"


def table_rows(frame: pl.DataFrame) -> list[list[str]]:
    """Render the table as display cells, in ``TABLE_HEADERS`` order.

    Args:
        frame: A table with ``TABLE_COLUMNS``.

    Returns:
        One list of strings per row; a missing dose or score is ``NOT_REPORTED``.
    """
    return [
        [
            _cell(row[column]) if column in _DISPLAY_NUMERIC_COLUMNS else row[column] or ""
            for column in TABLE_COLUMNS
        ]
        for row in frame.select(TABLE_COLUMNS).iter_rows(named=True)
    ]


def sort_key(params: Mapping[str, str]) -> str:
    """Return the requested sort key, or the default when it is not one we offer."""
    requested = params.get("sort", "")
    return requested if requested in dict(SORT_OPTIONS) else DEFAULT_SORT


def row_view(params: Mapping[str, str]) -> str:
    """Return the rows the reader chose: ``EVERY_DOSE``, or the default ``BEST_DOSE``."""
    return EVERY_DOSE if params.get(ROWS_PARAMETER) == EVERY_DOSE else BEST_DOSE


def select_rows(
    frame: pl.DataFrame, params: Mapping[str, str], doses: pl.DataFrame | None = None
) -> pl.DataFrame:
    """Apply a reader's rows, filters, search and sort — the one selection for view and export.

    The row switch picks the frame: the dose rows when the reader chose every
    dose and they exist, the compound rows otherwise, so a generation without
    ``doses.parquet`` answers every request with the default. Every control
    then applies to each row of that frame. The search is the shared data
    table's own semantics (a case-insensitive substring of any rendered cell,
    ``cms/services/data_table.py``), applied here too so the CSV export carries
    exactly the rows the table counts.

    Args:
        frame: The compound table, with ``TABLE_COLUMNS``.
        params: The request's query parameters.
        doses: The dose rows (``build_dose_table``), or ``None`` when there are none.

    Returns:
        The selected rows in ``TABLE_COLUMNS`` order, sorted, unscored rows last;
        ties break on compound id, then dose.
    """
    if doses is not None and row_view(params) == EVERY_DOSE:
        frame = doses
    selected = frame.select(TABLE_COLUMNS)
    for parameter, (column, is_lower) in RANGE_FILTERS.items():
        bound = _number(params.get(parameter, ""))
        if bound is None:
            continue
        selected = selected.filter(pl.col(column) >= bound if is_lower else pl.col(column) <= bound)
    if params.get("hits"):
        selected = selected.filter(pl.col("morphology_score") > HIT_THRESHOLD)

    term = str(params.get("search", "")).strip().lower()
    if term:
        mask = [
            any(term in strip_tags(str(cell)).lower() for cell in row)
            for row in table_rows(selected)
        ]
        selected = selected.filter(pl.Series(mask, dtype=pl.Boolean))

    key = sort_key(params)
    if key == COMPOUND_SORT:
        return selected.sort(["cbkid", "dose_um"], nulls_last=True)
    return selected.sort(
        [key.lstrip("-"), "cbkid", "dose_um"],
        descending=[key.startswith("-"), False, False],
        nulls_last=True,
    )


def filter_state(params: Mapping[str, str]) -> dict[str, str]:
    """Return the reader's current controls, cleaned, for the form to re-render."""
    state = {
        parameter: params.get(parameter, "")
        for parameter in RANGE_FILTERS
        if _number(params.get(parameter, "")) is not None
    }
    state["hits"] = "1" if params.get("hits") else ""
    state["sort"] = sort_key(params)
    state[ROWS_PARAMETER] = row_view(params)
    return state
