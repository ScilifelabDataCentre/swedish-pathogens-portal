"""Constant variables/values for the Critical Microbes dashboard visualisation."""

from dataclasses import dataclass

# Columns needed inside the user uploaded region_status.csv
REGION_STATUS_COLUMNS = ("region", "status", "status_date")

# Columns needed inside the user uploaded available_datasets.csv
# "Short name" links each dataset to its rows in variables.csv.
AVAILABLE_DATASETS_COLUMNS = (
    "Short name",
    "Dataset / register",
    "Provider",
    "Category",
    "What it contains",
    "Potential study use",
    "Year coverage",
)

# Columns needed inside the user uploaded variables.csv, one row per variable.
VARIABLES_COLUMNS = ("Short name", "Variable", "Data type", "Description")

# Column headers for the available datasets table, in display order.
AVAILABLE_DATASETS_HEADERS = (
    "Dataset / register",
    "Provider",
    "Category",
    "What it contains",
    "Potential study use",
    "Year coverage",
    "Variables",
)

# The CSV files in the uploaded zip, and the columns each must have.
SOURCE_FILE_COLUMNS = {
    "region_status.csv": REGION_STATUS_COLUMNS,
    "available_datasets.csv": AVAILABLE_DATASETS_COLUMNS,
    "variables.csv": VARIABLES_COLUMNS,
}


@dataclass(frozen=True)
class Status:
    """Where a region is in the data requesting process."""

    in_swedish: str
    in_english: str
    hex_colour: str  # Colour for the region on the map.


# Possible statuses for a region in the data requesting process.
DATA_STATUSES = (
    Status("Ej sänd", "Communication planned", "#2166ac"),
    Status("Under behandling", "Under review", "#92c5de"),
    Status("Dataleverans inkommande", "Data delivery in progress", "#fdb863"),
    Status("Levererat", "Data available", "#e66101"),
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
    "hovertemplate": ("<b>%{location}</b><br>%{customdata[0]}%{customdata[1]}<extra></extra>"),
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
