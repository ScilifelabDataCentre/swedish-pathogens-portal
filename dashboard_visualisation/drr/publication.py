"""Per-screen compound basis for a DRR dataset: which compounds a page publishes (C-Q34).

The A549-ACE2 validation screen measured 624 treated compounds, and the paper
publishes data for about half of them: Table S8 scores some, and the authors'
own PLS-DA input holds the rest of what they analysed. The screen's authors
asked that the page stay consistent with the publication, so a treated compound
is published only when Table S8 scores it after the name-and-dose join, or its
id is in the authors' input. Control rows are never removed: the radars and the
PCA's colourings contrast against them.

Like the plate basis, the rule is declared here per dataset slug, not passed at
run time, and it is applied once to the feature table, after the plate exclusion
and before anything is derived, so the downloads, the counts, the table, the
plate map and every figure share one basis. An unregistered slug raises; a
screen without the rule says so with ``None``. The removed ids are counted in
``summary.json`` and reach only the digests, as the excluded plate stems do.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from typing import Any

import polars as pl

from .loader import FeatureTable
from .radar import TREATMENT_POPULATION
from .table import build_compound_table, tested_doses, treated_ids

# Publish a treated compound when Table S8 scores it, or the authors' input holds it.
PUBLISHED_DATA_BASIS = "table-s8-or-authors-input"

# One entry per screen, keyed by dataset slug: the rule deciding which treated
# compounds the page publishes, or ``None`` for every one. A slug that is not here
# stops a precompute run.
COMPOUND_BASES: dict[str, str | None] = {
    "sars-cov2-a549-ace2-validation": PUBLISHED_DATA_BASIS,
}


def compound_basis(dataset_slug: str) -> str | None:
    """Return the rule deciding which treated compounds one dataset publishes.

    Args:
        dataset_slug: The dataset slug, matching both the page slug and
            ``DrrDatasetData.dataset_slug``.

    Returns:
        The basis name, or ``None`` when the screen publishes every compound.

    Raises:
        ValueError: If no basis is registered for the slug. Defaulting to "every
            compound" would republish what the screen's basis leaves out.
    """
    try:
        return COMPOUND_BASES[dataset_slug]
    except KeyError as error:
        raise ValueError(
            f"No compound basis is registered for dataset slug '{dataset_slug}'. Declare "
            "which compounds this screen publishes in COMPOUND_BASES — None if every one — "
            f"rather than publishing every compound by default. Registered: "
            f"{sorted(COMPOUND_BASES)}."
        ) from error


def unpublished_compounds(
    table: FeatureTable,
    compound_index: pl.DataFrame,
    s8: pl.DataFrame,
    names: pl.DataFrame,
) -> list[str]:
    """List the treated compounds neither Table S8 scores nor the authors' input holds.

    "Scored" means what the compound table shows: a morphology score after the
    name-and-dose join, so a compound whose name S8 lists only at doses it was
    never measured at is not scored. The authors' input is matched on the raw
    id, as the name lookup is.

    Args:
        table: The feature table, after the plate exclusion.
        compound_index: The index built from that table (``build_compound_index``).
        s8: Table S8, from ``load_table_s8``.
        names: The authors' input, from ``load_compound_names``.

    Returns:
        The treated ids to remove, sorted. Control-only ids are never listed.
    """
    treated = treated_ids(table.frame)
    compound_table, _ = build_compound_table(compound_index, treated, s8, tested_doses(table.frame))
    scored = set(compound_table.filter(pl.col("morphology_score").is_not_null())["cbkid"])
    authors = set(names["cbkid"].cast(pl.String).drop_nulls())
    return sorted(set(treated) - scored - authors)


def exclude_compounds(table: FeatureTable, cbkids: Iterable[str]) -> tuple[FeatureTable, int]:
    """Drop every treated well of the listed compounds.

    Args:
        table: The feature table, after the plate exclusion.
        cbkids: The compounds to remove, from ``unpublished_compounds``.

    Returns:
        The table without those wells, with its column split unchanged, and the
        number of rows removed. A control row stays even when its id is listed.
    """
    removed = (pl.col("pert_type") == TREATMENT_POPULATION) & pl.col("cbkid").cast(pl.String).is_in(
        sorted(set(cbkids))
    )
    kept = table.frame.filter(~removed)
    return dataclasses.replace(table, frame=kept), table.frame.height - kept.height


def compound_basis_token(basis: str | None, cbkids: Iterable[str]) -> str:
    """Return a token naming the compound basis, for the digests.

    A change of rule, or of which compounds it removes, moves every artefact
    while the input files may not move, so the token carries both: the render
    caches are busted and the data-updated date sees new data, as with the plate
    basis (FREYA-3128). The ids go into the digests only.

    Args:
        basis: The screen's basis, from ``compound_basis``.
        cbkids: The compounds the run removed.

    Returns:
        The basis name and the distinct ids sorted, present even when none was
        removed, and distinct for a screen without the rule.
    """
    return f"compound-basis:{basis or ''}:" + ",".join(sorted(set(cbkids)))


def compound_basis_report(
    *, basis: str | None, unpublished: list[str], n_rows_excluded: int
) -> dict[str, Any]:
    """Describe the compound basis a run used, for ``summary.json``.

    The removed compounds are counted, not named.

    Args:
        basis: The screen's basis, from ``compound_basis``.
        unpublished: The compounds the run removed.
        n_rows_excluded: How many wells that removed.

    Returns:
        A JSON-serialisable dict.
    """
    return {
        "basis": basis,
        "n_compounds_excluded": len(unpublished),
        "n_rows_excluded": n_rows_excluded,
    }
