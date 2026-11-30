"""Tests for the CRITICAL Microbes region status map."""

from pathlib import Path

import plotly.graph_objects as go
import polars as pl
from django.test import SimpleTestCase

from dashboard_visualisation.critical_microbes.constants import DATA_STATUSES
from dashboard_visualisation.critical_microbes.request_status_map_plot import (
    get_critical_microbes_request_status_map_plot,
)
from dashboard_visualisation.utils.uploads import read_csv_dataframe

SAMPLE_CSV = (
    Path(__file__).resolve().parent.parent / "fixtures" / "critical_microbes" / "region_status.csv"
)


class TestGetCriticalMicrobesRequestStatusMapPlot(SimpleTestCase):
    """Test the get_critical_microbes_request_status_map_plot function."""

    def setUp(self) -> None:
        """Build the figure from the sample file."""
        self.fig = get_critical_microbes_request_status_map_plot(read_csv_dataframe(SAMPLE_CSV))

    def test_one_choropleth_per_status_in_pipeline_order(self) -> None:
        """Traces follow DATA_STATUSES with English names and status colours."""
        trace_names = [trace.name for trace in self.fig.data]
        trace_colours = [trace.colorscale[0][1] for trace in self.fig.data]

        self.assertTrue(all(isinstance(trace, go.Choropleth) for trace in self.fig.data))
        self.assertEqual(trace_names, [status.in_english for status in DATA_STATUSES])
        self.assertEqual(trace_colours, [status.hex_colour for status in DATA_STATUSES])

    def test_each_region_in_exactly_one_trace(self) -> None:
        """Every region in the CSV is drawn once."""
        locations = [region for trace in self.fig.data for region in trace.locations]
        self.assertCountEqual(locations, read_csv_dataframe(SAMPLE_CSV)["region"].to_list())

    def test_empty_status_keeps_legend_entry(self) -> None:
        """Statuses with no regions still have an (empty) trace."""
        data = pl.DataFrame(
            {"region": ["Uppsala"], "status": ["Ej sänd"], "status_date": [None]},
            schema={"region": pl.String, "status": pl.String, "status_date": pl.String},
        )

        fig = get_critical_microbes_request_status_map_plot(data)

        self.assertEqual([len(trace.locations) for trace in fig.data], [1, 0, 0, 0])

    def test_hover_shows_english_swedish_and_date(self) -> None:
        """Hover data holds the English label, the Swedish value and the date line."""
        delivered = self.fig.data[-1]

        self.assertEqual(list(delivered.locations), ["Västerbotten"])
        self.assertEqual(
            list(delivered.customdata[0]), ["Data available", "(Levererat)", "<br>Since 2026-11-14"]
        )

    def test_hover_has_no_date_for_ej_sand(self) -> None:
        """Regions without a date get no Since line."""
        planned = self.fig.data[0]
        self.assertTrue(all(row[2] == "" for row in planned.customdata))
