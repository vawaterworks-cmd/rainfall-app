"""Tamil Nadu gridded daily rainfall downloader (prototype).

Run:  streamlit run app.py
"""
import pandas as pd
import pydeck as pdk
import streamlit as st

import place_search as ps
import rainfall_core as rc
from streamlit_searchbox import st_searchbox

st.set_page_config(page_title="TN Rainfall Downloader", page_icon="🌧️", layout="wide")
# ---- Credit / about text: edit the values below ----------------------------------
AUTHOR = "Er. R.P. Vijay Aravinth"
ROLE = "Freelance Hydrologist"
CREDIT = f"{AUTHOR}, {ROLE}"
YEAR = 2026
PURPOSE = ("This app makes rainfall data acquisition easier for hydrological studies "
           "of smaller catchments.")
DATA_SOURCE = ("India Meteorological Department (IMD) 0.25° × 0.25° gridded daily rainfall, "
               "1925–2025, processed for Tamil Nadu.")
SEASON_NOTE = ("Seasons: South West Monsoon = June to September; North East Monsoon = October to December; "
               "Annual = January to December. Annual and seasonal totals are shown only for years "
               "with data on every day of the period.")
DATA_NOTE = ("Rainfall values of the early decades may be less reliable than recent years, "
             "because fewer rain gauge stations were available then.")
ABOUT = [
    "Tamil Nadu gridded rainfall",
    PURPOSE,
    f"Tool created by {CREDIT}. © {YEAR} {AUTHOR}. All rights reserved (tool and its layout).",
    f"Data source: {DATA_SOURCE}",
    SEASON_NOTE,
    f"Note: {DATA_NOTE}",
    "Grid coordinate [X,Y] = [longitude, latitude] of the 0.25° grid centre.",
]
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
    f"""<div class="hero"><div class="hero-title">Tamil Nadu gridded rainfall</div>
<p>Daily, annual and seasonal rainfall for any place in Tamil Nadu, taken from IMD's 0.25° grid (about 27 km) for 1925–2025, as ready-to-use Excel files.</p>
<p class="by">Created by {CREDIT}. © {YEAR} {AUTHOR}. Data: IMD gridded rainfall.</p></div>""",
    unsafe_allow_html=True,
)
with st.expander("About this app and data"):
    st.write(PURPOSE)
    st.write(DATA_SOURCE)
    st.write(SEASON_NOTE)
    st.write(DATA_NOTE)
    st.write("The rainfall data belongs to IMD; please acknowledge IMD when you use it.")


@st.cache_resource
def get_ds():
    return rc.load_dataset()


@st.cache_resource
def get_valid(_ds):
    return rc.grid_valid_days(_ds)


try:
    ds = get_ds()
except FileNotFoundError:
    st.error("Rainfall data not found. Run `python prepare_data.py --start 1925 --end 2025` first.")
    st.stop()

years = pd.DatetimeIndex(ds["time"].values).year
y_min, y_max = int(years.min()), int(years.max())

# ---------------------------------------------------------------- 1. Place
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
place = point[0].split(",")[0] if point else ""

if point is None:
    st.stop()

_, lat, lon = point
if not (rc.nearest_grid(ds, lat, lon) and ds.lat.min() - 0.2 <= lat <= ds.lat.max() + 0.2
        and ds.lon.min() - 0.2 <= lon <= ds.lon.max() + 0.2):
    st.error("That location is outside the Tamil Nadu data area.")
    st.stop()

# ---------------------------------------------------------------- 2. Grids
st.subheader("2. Choose grid(s)")
cands = rc.candidate_grids(ds, lat, lon, radius=1, valid=get_valid(ds))
total_days = ds.sizes["time"]
labels = {}
for g in cands:
    tag = ("  (nearest)" if g["is_nearest"] else "") + ("  (NO DATA)" if g["valid_days"] == 0 else "")
    labels[f"[{g['lon']:.2f}, {g['lat']:.2f}]  –  {g['dist_km']:.1f} km{tag}"] = g
default = next((k for k, g in labels.items() if g["valid_days"] > 0), None)  # nearest grid that has data
if any(g["is_nearest"] and g["valid_days"] == 0 for g in cands):
    st.warning("The nearest grid has no rainfall data (it is probably over the sea). "
               "A neighbouring grid with data is selected instead.")
picked = st.multiselect("Grids (X = longitude, Y = latitude)", list(labels),
                        default=[default] if default else [])

h = rc.GRID_STEP / 2
polys = []
for k, g in labels.items():
    polys.append({
        "polygon": [[g["lon"] - h, g["lat"] - h], [g["lon"] + h, g["lat"] - h],
                    [g["lon"] + h, g["lat"] + h], [g["lon"] - h, g["lat"] + h]],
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

# ---------------------------------------------------------------- 3. Download
st.subheader("3. Download")
c0, r1, r2 = st.columns([2, 1, 1])
data_type = c0.selectbox("Data type", ["Daily", "Annual", "Seasonal", "Monthly (coming soon)"])
start_y = r1.number_input("From year", y_min, y_max, y_min)
end_y = r2.number_input("To year", y_min, y_max, y_max)

if data_type.startswith("Monthly"):
    st.info("Monthly data is not available yet.")
elif not picked:
    st.info("Select at least one grid.")
elif start_y > end_y:
    st.error("'From year' must not be after 'To year'.")
elif any(labels[k]["valid_days"] == 0 for k in picked):
    st.error("A selected grid has no rainfall data (over the sea or outside the data area). "
             "Untick it and choose a grid that is not marked NO DATA.")
else:
    for k in picked:
        miss = total_days - labels[k]["valid_days"]
        if miss:
            st.caption(f"Grid {k.split('–')[0].strip()} has {miss:,} days without data "
                       f"out of {total_days:,}. Annual and seasonal totals are left blank for years with missing days.")
    sel = [(labels[k]["lat"], labels[k]["lon"]) for k in picked]
    xlsx = rc.build_excel(ds, sel, int(start_y), int(end_y), data_type, about=ABOUT)
    fname = f"{data_type.lower()}_rainfall_{(place or 'point').replace(' ', '_')}_{int(start_y)}-{int(end_y)}.xlsx"
    st.download_button("⬇️ Download Excel", xlsx, file_name=fname,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
