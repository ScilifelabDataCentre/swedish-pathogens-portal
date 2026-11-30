"""Generate the region data request status map for the CRITICAL Microbes dashboard."""

import json
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
import polars as pl

from dashboard_visualisation.critical_microbes.constants import (
    CHOROPLETH_GEO,
    CHOROPLETH_LAYOUT,
    CHOROPLETH_TRACE_STYLE,
    DATA_STATUSES,
)


def get_critical_microbes_request_status_map_plot(data: pl.DataFrame) -> go.Figure:
    """Choropleth of Sweden's regions. Coloured according to their data request status."""
    geojson_file = Path(__file__).resolve().parent.parent / "map_data" / "sweden-counties.geojson"
    with geojson_file.open(encoding="utf-8") as geojson:
        sweden_regions_geojson: dict[str, Any] = json.load(geojson)

    fig = go.Figure()
    for status in DATA_STATUSES:
        rows = data.filter(pl.col("status") == status.in_swedish)
        regions = rows["region"].to_list()
        hover_data: list[list[str]] = []
        for status_date in rows["status_date"].to_list():
            since = "" if status_date is None else f"<br>Since {status_date}"
            hover_data.append([status.in_english, f"({status.in_swedish})", since])

        fig.add_trace(
            go.Choropleth(
                geojson=sweden_regions_geojson,
                locations=regions,
                z=[1] * len(regions),
                colorscale=[[0, status.hex_colour], [1, status.hex_colour]],
                name=status.in_english,
                customdata=hover_data,
                **CHOROPLETH_TRACE_STYLE,
            )
        )

    fig.update_geos(**CHOROPLETH_GEO)
    fig.update_layout(**CHOROPLETH_LAYOUT)
    return fig
