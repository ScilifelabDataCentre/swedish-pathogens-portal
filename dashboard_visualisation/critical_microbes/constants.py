"""Constant variables/values for the Critical Microbes dashboard visualisation."""

from dataclasses import dataclass

# Columns needed inside the user uploaded region_status.csv
REGION_STATUS_COLUMNS = ("region", "status", "status_date")

# Columns needed inside the user uploaded available_datasets.csv
AVAILABLE_DATASETS_COLUMNS = (
    "Dataset / register",
    "Provider",
    "Category",
    "What it contains",
    "Potential study use",
    "Year coverage",
    "Variables",
    "Documentation",
)

# The CSV files in the uploaded zip, and the columns each must have.
SOURCE_FILE_COLUMNS = {
    "region_status.csv": REGION_STATUS_COLUMNS,
    "available_datasets.csv": AVAILABLE_DATASETS_COLUMNS,
}


@dataclass(frozen=True)
class Status:
    """Where a region is in the data requesting process."""

    in_swedish: str
    in_english: str
    hex_colour: str  # Colour for the region on the map.


# Possible statuses for a region in the data requesting process.
DATA_STATUSES = (
    Status("Ej sänd", "Communication planned", "#84b9f3"),
    Status("Under behandling", "Under review", "#338ced"),
    Status("Dataleverans inkommande", "Data delivery in progress", "#1b64be"),
    Status("Levererat", "Data available", "#0e3d7e"),
)

# ---------------------------------------------------------------------------------------
# Plot settings
# ---------------------------------------------------------------------------------------

FONT_FAMILY = "IBM Plex Sans"

CHOROPLETH_TRACE_STYLE = {
    "featureidkey": "properties.name",
    "showscale": False,
    "showlegend": True,
    "marker": {"line": {"color": "white", "width": 1}},
    "hovertemplate": (
        "<b>%{location}</b><br>%{customdata[0]}<br>"
        "<i>%{customdata[1]}</i>%{customdata[2]}<extra></extra>"
    ),
}

CHOROPLETH_GEO = {"fitbounds": "locations", "visible": False, "projection_type": "mercator"}

CHOROPLETH_LAYOUT = {
    "dragmode": False,
    "margin": {"r": 0, "t": 0, "l": 0, "b": 0},
    "paper_bgcolor": "rgba(0,0,0,0)",
    "geo_bgcolor": "rgba(0,0,0,0)",
    "font": {"family": FONT_FAMILY, "size": 14},
    "hoverlabel": {"bgcolor": "white", "font": {"family": FONT_FAMILY, "color": "black"}},
    "legend": {
        "title": {"text": "<b>Status</b>"},
        "x": 0,
        "y": 1,
        "xanchor": "left",
        "yanchor": "top",
        "itemclick": False,
        "itemdoubleclick": False,
    },
}
