"""India gridded daily rainfall downloader (by place or by basin).

Run:  streamlit run app.py
"""
import json

import pandas as pd
import pydeck as pdk
import streamlit as st
from shapely.geometry import box, mapping

import basin_utils as bu
import place_search as ps
import rainfall_core as rc
from streamlit_searchbox import st_searchbox

st.set_page_config(page_title="India Rainfall Downloader", page_icon="🌧️", layout="wide")
# ---- Credit / about text: edit the values below ----------------------------------
AUTHOR = "Er. R.P. Vijay Aravinth"
ROLE = "Freelance Hydrologist"
CREDIT = f"{AUTHOR}, {ROLE}"
YEAR = 2026
PURPOSE = ("This app makes rainfall data acquisition easier for hydrological studies "
           "of small and medium catchments.")
DATA_SOURCE = ("India Meteorological Department (IMD) 0.25° × 0.25° gridded daily rainfall, "
               "1925–2025, covering India.")
SEASON_NOTE = ("Seasons: Winter = January to February; Pre-Monsoon = March to May; "
               "South West Monsoon = June to September; North East Monsoon (post-monsoon) = October to December; "
               "Annual = January to December. Annual and seasonal totals are shown only for years "
               "with data on every day of the period.")
DATA_NOTE = ("Rainfall values of the early decades may be less reliable than recent years, "
             "because fewer rain gauge stations were available then.")
BASIN_NOTE = ("Basin download: every 0.25° grid cell that overlaps the basin (plus the optional buffer) "
              "is included, one sheet per grid.")
ABOUT = [
    "India gridded rainfall",
    PURPOSE,
    f"Tool created by {CREDIT}. © {YEAR} {AUTHOR}. All rights reserved (tool and its layout).",
    f"Data source: {DATA_SOURCE}",
    SEASON_NOTE,
    f"Note: {DATA_NOTE}",
    "Grid coordinate [X,Y] = [longitude, latitude] of the 0.25° grid centre.",
]
MAX_GRIDS_SOFT = 60   # warn above this many sheets (daily files get big and slow)
MAX_DAILY_CELLS = 1_500_000   # hard limit for Daily files: grids x years x 366 (keeps memory in check)
# -------------------------------------------------------------------------------

STYLE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:wght@500;600&display=swap');
html, body, .stApp, label, input, button, [data-testid="stMarkdownContainer"] {font-family:'IBM Plex Sans', sans-serif;}
.block-container {max-width:1080px; padding-top:1.2rem;}
footer {visibility:hidden;}
.stApp .hero {position:relative; overflow:hidden; background-color:#0B3C49; color:#EAF4F6; border-radius:6px;
  padding:2.4rem 2rem 1.8rem; margin-bottom:1.2rem; background-size:44px 44px;
  background-image:linear-gradient(rgba(255,255,255,.07) 1px, transparent 1px),
                   linear-gradient(90deg, rgba(255,255,255,.07) 1px, transparent 1px);}
.stApp .hero:after {content:""; position:absolute; left:880px; top:44px; width:44px; height:44px; background:rgba(232,163,61,.92);}
.stApp .hero-title {font-family:'IBM Plex Serif', serif; font-size:2.4rem; font-weight:600; line-height:1.15; margin:0 0 .7rem;}
.stApp .hero p {color:#CFE3E8; max-width:62ch; margin:.2rem 0; font-size:1.02rem; line-height:1.55;}
.stApp .hero p.by {font-size:.88rem; color:#9CC3CC; margin-top:1.1rem;}
.stApp h3 {font-family:'IBM Plex Serif', serif; border-left:4px solid #2A7F9E; padding-left:.7rem; margin-top:1.6rem;}
[data-testid="stExpander"] {border:1px solid #BFD3D8; border-radius:4px; background:#fff;}
[data-testid="stDownloadButton"] button {background:#0B3C49; border:0; border-radius:4px; padding:.65rem 1.6rem;}
[data-testid="stDownloadButton"] button p {color:#fff; font-weight:600; font-size:1rem;}
[data-testid="stDownloadButton"] button:hover {background:#2A7F9E;}
</style>
"""
st.markdown(STYLE, unsafe_allow_html=True)
st.markdown(
    f"""<div class="hero"><div class="hero-title">India gridded rainfall</div>
<p>Daily, annual and seasonal rainfall for any place or river basin in India, taken from IMD's 0.25° grid (about 27 km) for 1925–2025, as ready-to-use Excel files.</p>
<p class="by">Created by {CREDIT}.<br>© {YEAR} {AUTHOR}.<br>Data: IMD gridded rainfall.</p></div>""",
    unsafe_allow_html=True,
)
with st.expander("About this app and data"):
    st.write(PURPOSE)
    st.write(DATA_SOURCE)
    st.write(SEASON_NOTE)
    st.write(BASIN_NOTE)
    st.write(DATA_NOTE)
    st.write("The rainfall data belongs to IMD; please acknowledge IMD when you use it.")


@st.cache_resource(show_spinner="Loading rainfall data (the first start can take a few minutes)...")
def get_ds():
    return rc.load_dataset()


@st.cache_resource
def get_valid(_ds):
    return rc.grid_valid_days(_ds)


try:
    ds = get_ds()
except FileNotFoundError:
    st.error("Rainfall data not found. Run `python prepare_data.py --start 1925 --end 2025` first "
             "(creates data/india_rain.nc), or set the RAIN_DATA_URL secret to download it.")
    st.stop()

valid = get_valid(ds)
years = pd.DatetimeIndex(ds["time"].values).year
y_min, y_max = int(years.min()), int(years.max())
total_days = ds.sizes["time"]
H = rc.GRID_STEP / 2


def cell_info(lat, lon):
    """Data availability of one grid cell (uses candidate_grids with radius=0 -> just that cell)."""
    for g in rc.candidate_grids(ds, lat, lon, radius=0, valid=valid):
        if abs(g["lat"] - lat) < 1e-6 and abs(g["lon"] - lon) < 1e-6:
            return g
    return None


def geojson_feature(geom, tol=0.002):
    return {"type": "Feature", "properties": {}, "geometry": mapping(geom.simplify(tol))}


# ---------------------------------------------------------------- Mode
mode = st.radio("How do you want to select the area?", ["By place", "By basin (shapefile)"],
                horizontal=True)

sel = []          # [(lat, lon), ...] grids that will be downloaded
area_name = ""    # used in the file name

if mode == "By place":
    # ------------------------------------------------------------ 1. Place
    st.subheader("1. Find the place")
    st.caption("Start typing the village / town / city. Suggestions appear below the box "
               "with district and state, so pick the right one.")

    def _search(term: str):
        try:
            st.session_state["search_error"] = False
            return ps.search(term)
        except Exception:  # network problem / server busy
            st.session_state["search_error"] = True
            return []

    chosen = st_searchbox(_search, placeholder="e.g. Pollachi", key="place_box")
    if st.session_state.get("search_error"):
        st.warning("Place suggestions are not available right now. Try again in a minute, "
                   "or enter the coordinates below.")

    with st.expander("Or enter coordinates directly"):
        m1, m2 = st.columns(2)
        man_lat = m1.number_input("Latitude", value=0.0, format="%.5f")
        man_lon = m2.number_input("Longitude", value=0.0, format="%.5f")

    point = None
    if man_lat and man_lon:
        point = ("Manual coordinates", man_lat, man_lon)
    elif chosen:
        lat_s, lon_s, label = chosen.split("|", 2)
        point = (label, float(lat_s), float(lon_s))
        st.success(f"Selected: {label}")
    area_name = point[0].split(",")[0] if point else ""

    if point is None:
        st.stop()

    _, lat, lon = point
    if not (rc.nearest_grid(ds, lat, lon) and ds.lat.min() - 0.2 <= lat <= ds.lat.max() + 0.2
            and ds.lon.min() - 0.2 <= lon <= ds.lon.max() + 0.2):
        st.error("That location is outside the India data area.")
        st.stop()

    # ------------------------------------------------------------ 2. Grids
    st.subheader("2. Choose grid(s)")
    cands = rc.candidate_grids(ds, lat, lon, radius=1, valid=valid)
    labels = {}
    for g in cands:
        tag = ("  (nearest)" if g["is_nearest"] else "") + ("  (NO DATA)" if g["valid_days"] == 0 else "")
        labels[f"[{g['lon']:.2f}, {g['lat']:.2f}]  –  {g['dist_km']:.1f} km{tag}"] = g
    default = next((k for k, g in labels.items() if g["valid_days"] > 0), None)
    if any(g["is_nearest"] and g["valid_days"] == 0 for g in cands):
        st.warning("The nearest grid has no rainfall data (it is probably over the sea). "
                   "A neighbouring grid with data is selected instead.")
    picked = st.multiselect("Grids (X = longitude, Y = latitude)", list(labels),
                            default=[default] if default else [])

    polys = []
    for k, g in labels.items():
        polys.append({
            "polygon": [[g["lon"] - H, g["lat"] - H], [g["lon"] + H, g["lat"] - H],
                        [g["lon"] + H, g["lat"] + H], [g["lon"] - H, g["lat"] + H]],
            "name": k,
            "color": [42, 127, 158, 160] if k in picked else [150, 160, 165, 60],
        })
    st.pydeck_chart(pdk.Deck(
        layers=[
            pdk.Layer("PolygonLayer", polys, get_polygon="polygon", get_fill_color="color",
                      get_line_color=[40, 40, 40], line_width_min_pixels=1, pickable=True),
            pdk.Layer("ScatterplotLayer", [{"p": [lon, lat]}], get_position="p",
                      get_radius=600, get_fill_color=[232, 163, 61], radius_min_pixels=6),
        ],
        initial_view_state=pdk.ViewState(latitude=lat, longitude=lon, zoom=8),
        tooltip={"text": "{name}"},
    ))
    st.caption("Amber dot = the place. Blue squares = selected grid cells (0.25° × 0.25°).")

    if not picked:
        st.info("Select at least one grid.")
    elif any(labels[k]["valid_days"] == 0 for k in picked):
        st.error("A selected grid has no rainfall data (over the sea or outside the data area). "
                 "Untick it and choose a grid that is not marked NO DATA.")
    else:
        sel = [(labels[k]["lat"], labels[k]["lon"]) for k in picked]
        for k in picked:
            miss = total_days - labels[k]["valid_days"]
            if miss:
                st.caption(f"Grid {k.split('–')[0].strip()} has {miss:,} days without data "
                           f"out of {total_days:,}. Annual and seasonal totals are left blank for years with missing days.")

else:
    # ------------------------------------------------------------ 1. Basin
    st.subheader("1. Upload the basin boundary")
    st.caption("Upload a zipped shapefile (.zip containing .shp, .shx, .dbf, .prj), or a GeoJSON / GPKG / KML file. "
               "Any coordinate system is fine if the .prj is included.")
    up = st.file_uploader("Basin file", type=["zip", "shp", "shx", "dbf", "prj", "cpg",
                                              "geojson", "json", "gpkg", "kml"],
                          accept_multiple_files=True)
    if not up:
        st.stop()
    try:
        gdf, crs_assumed, area_name = bu.read_basin(up)
    except Exception as e:
        st.error(f"Could not read the basin file: {e}")
        st.stop()
    if crs_assumed:
        st.warning("The file has no coordinate system (.prj missing). It is assumed to be in "
                   "latitude/longitude (EPSG:4326). If the map looks wrong, add the .prj file.")

    # ------------------------------------------------------------ 2. Buffer and grids
    st.subheader("2. Buffer and grid selection")
    b1, b2 = st.columns(2)
    buffer_km = b1.number_input("Buffer around basin (km)", min_value=0.0, max_value=100.0,
                                value=5.0, step=1.0,
                                help="Grids are picked using the basin boundary expanded outwards by this distance, "
                                     "so rainfall at the basin edges is also covered. Use 0 for no buffer.")
    rule = b2.radio("Grid rule",
                    ["Any overlap with basin + buffer (recommended)", "Grid centre inside basin + buffer"],
                    help="'Any overlap' includes every 0.25° cell touching the area, so edges are fully covered.")
    basin_geom, buf_geom = bu.basin_and_buffer(gdf, buffer_km)
    minx, miny, maxx, maxy = buf_geom.bounds
    if not (ds.lon.min() - 0.5 <= (minx + maxx) / 2 <= ds.lon.max() + 0.5
            and ds.lat.min() - 0.5 <= (miny + maxy) / 2 <= ds.lat.max() + 0.5):
        st.error("The basin lies outside the India data area. Check the file's coordinate system.")
        st.stop()

    cells = bu.select_cells(buf_geom, ds.lat.values, ds.lon.values, rc.GRID_STEP,
                            "centre" if rule.startswith("Grid centre") else "overlap")
    infos = {}
    for la, lo in cells:
        g = cell_info(la, lo)
        if g is not None:
            infos[(la, lo)] = g
    nodata = [c for c, g in infos.items() if g["valid_days"] == 0]
    good = [c for c in cells if c in infos and infos[c]["valid_days"] > 0]
    if not good:
        st.error("No grid with rainfall data falls in this basin (it may be outside the data area).")
        st.stop()
    sel = sorted(good, key=lambda c: (-c[0], c[1]))   # north to south, west to east

    st.success(f"{len(sel)} grid(s) selected for '{area_name}' with a {buffer_km:g} km buffer.")
    if nodata:
        st.caption(f"{len(nodata)} grid(s) were left out because they have no rainfall data (sea / outside data area).")
    partial = [c for c in sel if infos[c]["valid_days"] < total_days]
    if partial:
        st.caption(f"{len(partial)} grid(s) have some days without data. Annual and seasonal totals "
                   "are left blank for years with missing days.")
    if len(sel) > MAX_GRIDS_SOFT:
        st.warning(f"{len(sel)} grids means {len(sel)} sheets. Daily data for many years will give a very large "
                   "file and take a while; consider a shorter year range or Annual / Seasonal data.")

    cell_polys = [{
        "polygon": [[lo - H, la - H], [lo + H, la - H], [lo + H, la + H], [lo - H, la + H]],
        "name": f"[{lo:.2f}, {la:.2f}]",
        "color": [42, 127, 158, 140] if (la, lo) in set(sel) else [150, 160, 165, 60],
    } for la, lo in cells]
    layers = [
        pdk.Layer("PolygonLayer", cell_polys, get_polygon="polygon", get_fill_color="color",
                  get_line_color=[40, 40, 40], line_width_min_pixels=1, pickable=True),
    ]
    if buffer_km > 0:
        layers.append(pdk.Layer("GeoJsonLayer", geojson_feature(buf_geom), stroked=True, filled=False,
                                get_line_color=[232, 163, 61], line_width_min_pixels=2))
    layers.append(pdk.Layer("GeoJsonLayer", geojson_feature(basin_geom), stroked=True, filled=True,
                            get_fill_color=[11, 60, 73, 40], get_line_color=[11, 60, 73],
                            line_width_min_pixels=2))
    view = pdk.data_utils.compute_view([[minx - H, miny - H], [maxx + H, maxy + H]])
    st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, tooltip={"text": "{name}"}))
    st.caption("Dark outline = basin. Amber outline = buffer. Blue squares = grids that will be downloaded; "
               "grey squares = grids not used (no data).")

# ---------------------------------------------------------------- Download
if not sel:
    st.stop()

st.subheader("3. Download")
c0, r1, r2 = st.columns([2, 1, 1])
data_type = c0.selectbox("Data type", ["Daily", "Annual", "Seasonal", "Monthly (coming soon)"])
start_y = r1.number_input("From year", y_min, y_max, y_min)
end_y = r2.number_input("To year", y_min, y_max, y_max)

if data_type.startswith("Monthly"):
    st.info("Monthly data is not available yet.")
elif start_y > end_y:
    st.error("'From year' must not be after 'To year'.")
elif data_type == "Daily" and len(sel) * (int(end_y) - int(start_y) + 1) * 366 > MAX_DAILY_CELLS:
    max_grids = MAX_DAILY_CELLS // (366 * (int(end_y) - int(start_y) + 1))
    st.error(f"Too much daily data for one file ({len(sel)} grids x {int(end_y) - int(start_y) + 1} years). "
             f"With this year range, daily files are limited to {max_grids} grids. "
             "Shorten the year range, reduce the buffer, or choose Annual / Seasonal.")
else:
    about = ABOUT + ([BASIN_NOTE] if mode != "By place" else [])
    sig = (mode, area_name, tuple(sel), data_type, int(start_y), int(end_y))
    fname = (f"{data_type.lower()}_rainfall_{(area_name or 'area').replace(' ', '_')}"
             f"_{int(start_y)}-{int(end_y)}.xlsx")
    # Build only on click: a basin file can take a while, and Streamlit reruns on every widget change.
    if st.button(f"Prepare Excel file ({len(sel)} sheet{'s' if len(sel) > 1 else ''})"):
        with st.spinner("Building Excel file..."):
            st.session_state["xlsx"] = (sig, rc.build_excel(ds, sel, int(start_y), int(end_y),
                                                            data_type, about=about))
    ready = st.session_state.get("xlsx")
    if ready and ready[0] == sig:
        st.download_button("⬇️ Download Excel", ready[1], file_name=fname,
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
