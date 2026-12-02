"""Core logic: nearest-grid lookup, daily table building, Excel export.

Grid convention used everywhere: X = longitude, Y = latitude.
"""
from __future__ import annotations

import calendar
import io
import os
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

DATA_FILE = Path(__file__).parent / "data" / "india_rain.nc"
# If the data file is not next to the app (e.g. on a hosted app), it is downloaded once from this
# address. On Streamlit Cloud set it as a secret:  RAIN_DATA_URL = "https://..."
DATA_URL = os.environ.get("RAIN_DATA_URL", "")
GRID_STEP = 0.25  # IMD gridded rainfall resolution (degrees)

# Seasons used for the seasonal table: (first month, last month), inclusive.
# Delete or edit lines here if your definition differs.
SEASONS = {
    "Winter Rainfall (mm)": (1, 2),                # January - February
    "Pre-Monsoon Rainfall (mm)": (3, 5),           # March - May
    "South West Monsoon Rainfall (mm)": (6, 9),    # June - September
    "North East Monsoon Rainfall (mm)": (10, 12),  # October - December
}


def _download(url: str, path: Path) -> None:
    import requests

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
    tmp.replace(path)


def load_dataset(path: Path = DATA_FILE) -> xr.Dataset:
    """Open the preprocessed India rainfall file (dims: time, lat, lon; var: rain)."""
    if not path.exists():
        if not DATA_URL:
            raise FileNotFoundError(path)
        _download(DATA_URL, path)
    return xr.open_dataset(path)


def nearest_grid(ds: xr.Dataset, lat: float, lon: float) -> tuple[float, float]:
    """Return (grid_lat, grid_lon) of the grid centre nearest to the point."""
    g = ds.sel(lat=lat, lon=lon, method="nearest")
    return float(g["lat"]), float(g["lon"])


def grid_valid_days(ds: xr.Dataset):
    """Number of days with a real (non-missing) value for every grid -> array (lat, lon).

    Grids over the sea or outside the IMD land mask have 0. The all-India file stores this
    ("valid_days"), so nothing has to be scanned; older files fall back to counting.
    """
    if "valid_days" in ds:
        return ds["valid_days"].load()
    return ds["rain"].notnull().sum("time").compute()


def candidate_grids(ds: xr.Dataset, lat: float, lon: float, radius: int = 1, valid=None):
    """Nearest grid plus the surrounding ring(s) that exist in the dataset.

    Returns a list of dicts sorted by distance from the point:
    {lat, lon, dist_km, is_nearest, valid_days}.  `valid` is the result of
    grid_valid_days(); without it valid_days is None.
    """
    glat, glon = nearest_grid(ds, lat, lon)
    lats, lons = ds["lat"].values.round(4), ds["lon"].values.round(4)
    out = []
    for i in range(-radius, radius + 1):
        for j in range(-radius, radius + 1):
            la, lo = round(glat + i * GRID_STEP, 4), round(glon + j * GRID_STEP, 4)
            if la in lats and lo in lons:
                out.append(
                    {
                        "lat": la,
                        "lon": lo,
                        "dist_km": _haversine_km(lat, lon, la, lo),
                        "is_nearest": (i == 0 and j == 0),
                        "valid_days": (None if valid is None else
                                       int(valid.sel(lat=la, lon=lo, method="nearest"))),
                    }
                )
    return sorted(out, key=lambda d: d["dist_km"])


def _haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0088
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return float(2 * r * np.arcsin(np.sqrt(a)))


def daily_table(ds: xr.Dataset, grid_lat: float, grid_lon: float,
                start_year: int | None = None, end_year: int | None = None) -> pd.DataFrame:
    """Day-of-year (1..366) x year table of daily rainfall (mm) for one grid.

    * Missing / invalid values (NaN or negative, e.g. IMD's -999) are left blank.
    * Day 366 is blank in non-leap years.
    """
    s = ds["rain"].sel(lat=grid_lat, lon=grid_lon, method="nearest").to_series()
    s = s.where(s >= 0)  # IMD missing value is -999 -> NaN
    s.index = pd.DatetimeIndex(s.index)
    df = pd.DataFrame({"rain": s})
    df["year"] = df.index.year
    df["doy"] = df.index.dayofyear
    if start_year is not None:
        df = df[df["year"] >= start_year]
    if end_year is not None:
        df = df[df["year"] <= end_year]
    table = df.pivot(index="doy", columns="year", values="rain")
    table = table.reindex(range(1, 367))
    table.index.name = "Sl No/Year"
    table.columns.name = None
    return table


def _daily_frame(ds, grid_lat, grid_lon, start_year=None, end_year=None) -> pd.DataFrame:
    s = ds["rain"].sel(lat=grid_lat, lon=grid_lon, method="nearest").to_series()
    s = s.where(s >= 0)  # IMD missing value (-999) -> NaN
    s.index = pd.DatetimeIndex(s.index)
    df = pd.DataFrame({"rain": s})
    df["year"], df["month"] = df.index.year, df.index.month
    if start_year is not None:
        df = df[df["year"] >= start_year]
    if end_year is not None:
        df = df[df["year"] <= end_year]
    return df


def _period_total(df: pd.DataFrame, first_month: int, last_month: int) -> pd.Series:
    """Rainfall total per year over a month range.

    A year is reported only if every day of the period has data; otherwise it is
    left blank (e.g. the current, unfinished year), so incomplete totals never
    pass as real ones.
    """
    sub = df[(df["month"] >= first_month) & (df["month"] <= last_month)]
    g = sub.groupby("year")["rain"]
    total, count = g.sum(), g.count()
    expected = pd.Series(
        {y: sum(calendar.monthrange(y, m)[1] for m in range(first_month, last_month + 1))
         for y in total.index}
    )
    return total.where(count == expected)


def annual_table(ds, grid_lat, grid_lon, start_year=None, end_year=None) -> pd.DataFrame:
    df = _daily_frame(ds, grid_lat, grid_lon, start_year, end_year)
    out = _period_total(df, 1, 12).round(2).to_frame("Rainfall (mm)")
    out.index.name = "Year"
    return out


def seasonal_table(ds, grid_lat, grid_lon, start_year=None, end_year=None) -> pd.DataFrame:
    df = _daily_frame(ds, grid_lat, grid_lon, start_year, end_year)
    out = pd.DataFrame({name: _period_total(df, a, b).round(2) for name, (a, b) in SEASONS.items()})
    out.index.name = "Year"
    return out


def build_excel(ds: xr.Dataset, grids: list[tuple[float, float]],
                start_year: int | None = None, end_year: int | None = None,
                data_type: str = "Daily", about: list[str] | None = None) -> bytes:
    """One workbook, one sheet per grid, in the prescribed format:

        Row 1: Grid Coordinate [X,Y] | [lon, lat]
        Row 2: column headings (Daily: Sl No/Year | 1991 | 1992 ...;
               Annual: Year | Rainfall (mm); Seasonal: Year | one column per season)
        Row 3+: the values
    """
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for glat, glon in grids:
            name = f"{glon:.2f}E_{glat:.2f}N"[:31]
            if data_type == "Daily":
                table = daily_table(ds, glat, glon, start_year, end_year)
                ws_df = table.reset_index()
                ws_df.columns = ["Sl No/Year"] + [int(c) for c in table.columns]
                width = 10
            else:
                fn = annual_table if data_type == "Annual" else seasonal_table
                ws_df = fn(ds, glat, glon, start_year, end_year).reset_index()
                width = 34
            ws_df.to_excel(xw, sheet_name=name, index=False, startrow=1)
            ws = xw.sheets[name]
            ws["A1"] = "Grid Coordinate [X,Y]"
            ws["B1"] = f"[{glon:.2f}, {glat:.2f}]"
            _style(ws, width)
        if about:  # extra last sheet with credit / source notes; the data sheets stay untouched
            from openpyxl.styles import Font
            ws = xw.book.create_sheet("About")
            for i, line in enumerate(about, start=1):
                ws.cell(row=i, column=1, value=line).font = Font(name="Arial", bold=(i == 1))
            ws.column_dimensions["A"].width = 110
    return buf.getvalue()


def _style(ws, col_width: int = 10):
    from openpyxl.styles import Alignment, Font

    bold = Font(name="Arial", bold=True)
    body = Font(name="Arial")
    for row in ws.iter_rows():
        for c in row:
            c.font = body
    for c in ws[1] + ws[2]:
        c.font = bold
    ws.column_dimensions["A"].width = 22
    for col in range(2, ws.max_column + 1):
        ws.column_dimensions[ws.cell(row=2, column=col).column_letter].width = col_width
        for r in range(3, ws.max_row + 1):
            ws.cell(row=r, column=col).number_format = "0.00"
    ws.freeze_panes = "B3"
    for c in ws[3:ws.max_row]:
        c[0].alignment = Alignment(horizontal="center")
