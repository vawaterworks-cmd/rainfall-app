"""Helpers for basin (shapefile) based grid selection.

Needs: geopandas, shapely, pyproj  (pip install geopandas shapely pyproj pyogrio)
"""
import os
import tempfile
import zipfile

import geopandas as gpd
import numpy as np
from shapely import make_valid
from shapely.geometry import Point, box
from shapely.ops import unary_union
from shapely.prepared import prep

READABLE = (".shp", ".geojson", ".json", ".gpkg", ".kml")
# India-wide metric CRS (WGS84 / India NSF LCC). Used only to buffer in real kilometres.
METRIC_CRS = 7755


def read_basin(uploaded_files):
    """Read an uploaded zipped shapefile, loose .shp/.shx/.dbf/.prj files, GeoJSON, GPKG or KML.

    Returns (GeoDataFrame in EPSG:4326, crs_was_assumed: bool, name: str).
    """
    with tempfile.TemporaryDirectory() as tmp:
        for f in uploaded_files:
            fname = os.path.basename(f.name)
            path = os.path.join(tmp, fname)
            with open(path, "wb") as out:
                out.write(f.getbuffer())
            if fname.lower().endswith(".zip"):
                with zipfile.ZipFile(path) as z:
                    z.extractall(os.path.join(tmp, "unz"))
        found = []
        for root, _, files in os.walk(tmp):
            for fn in files:
                if fn.lower().endswith(READABLE):
                    found.append(os.path.join(root, fn))
        if not found:
            raise ValueError("No .shp / .geojson / .gpkg / .kml file found in the upload. "
                             "For a shapefile, upload one .zip containing .shp, .shx, .dbf and .prj.")
        found.sort(key=lambda p: (not p.lower().endswith(".shp"), p))
        gdf = gpd.read_file(found[0])
        name = os.path.splitext(os.path.basename(found[0]))[0]

    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    if gdf.empty:
        raise ValueError("The file has no polygon geometry.")
    gdf = gdf[gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
    if gdf.empty:
        raise ValueError("The file must contain polygon features (basin boundary), not lines or points.")
    assumed = gdf.crs is None
    if assumed:
        gdf = gdf.set_crs(4326)
    else:
        gdf = gdf.to_crs(4326)
    return gdf, assumed, name


def basin_and_buffer(gdf, buffer_km):
    """Return (basin_union, buffered_union), both shapely geometries in lon/lat (EPSG:4326)."""
    geoms = [make_valid(g) for g in gdf.geometry]
    basin = unary_union(geoms)
    if buffer_km <= 0:
        return basin, basin
    series = gpd.GeoSeries([basin], crs=4326)
    try:
        metric = series.to_crs(METRIC_CRS)
    except Exception:
        metric = series.to_crs(series.estimate_utm_crs())
    buffered = metric.buffer(buffer_km * 1000.0).to_crs(4326).iloc[0]
    return basin, buffered


def select_cells(geom, lats, lons, step, mode="overlap"):
    """Grid cells (lat, lon of cell centre) related to `geom`.

    mode = "overlap" : any part of the 0.25 deg cell overlaps geom (recommended, covers edges)
    mode = "centre"  : only cells whose centre lies inside geom
    If nothing qualifies (tiny basin), the cell containing the geometry's representative point is returned.
    """
    h = step / 2.0
    minx, miny, maxx, maxy = geom.bounds
    lons = np.asarray(lons)
    lats = np.asarray(lats)
    lon_c = lons[(lons >= minx - h) & (lons <= maxx + h)]
    lat_c = lats[(lats >= miny - h) & (lats <= maxy + h)]
    pg = prep(geom)
    out = []
    for la in lat_c:
        for lo in lon_c:
            if mode == "centre":
                ok = pg.contains(Point(lo, la))
            else:
                cell = box(lo - h, la - h, lo + h, la + h)
                ok = pg.intersects(cell) and geom.intersection(cell).area > 0
            if ok:
                out.append((float(la), float(lo)))
    if not out:
        p = geom.representative_point()
        la = float(lats[np.abs(lats - p.y).argmin()])
        lo = float(lons[np.abs(lons - p.x).argmin()])
        out.append((la, lo))
    return out
