"""Place suggestions while typing, using the Photon geocoder (OpenStreetMap data).

Photon is designed for search-as-you-type. Public server: fair use only.
Later this can be replaced by a local Tamil Nadu village list (instant and offline).
"""
from functools import lru_cache

import requests

PHOTON_URL = "https://photon.komoot.io/api/"
TN_BBOX = "76.0,7.9,80.5,13.8"  # minLon,minLat,maxLon,maxLat
ALLOWED_STATES = {"Tamil Nadu", "Puducherry"}


def _label(p: dict) -> str:
    parts = []
    for k in ("name", "district", "county", "state"):
        v = p.get(k)
        if v and v not in parts:
            parts.append(v)
    return ", ".join(parts)


@lru_cache(maxsize=512)
def _query(term: str, limit: int):
    r = requests.get(
        PHOTON_URL,
        params={"q": term, "limit": limit, "lang": "en", "bbox": TN_BBOX},
        headers={"User-Agent": "tn-rainfall-downloader"},
        timeout=8,
    )
    r.raise_for_status()
    return r.json().get("features", [])


def _from_photon(term: str, limit: int):
    out, seen = [], set()
    for f in _query(term, limit):
        p = f.get("properties", {})
        if p.get("state") and p["state"] not in ALLOWED_STATES:
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        label = _label(p)
        if not label or label in seen:
            continue
        seen.add(label)
        out.append((label, f"{lat}|{lon}|{label}"))
    return out


NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
TN_VIEWBOX = "76.0,13.8,80.5,7.9"  # left,top,right,bottom


@lru_cache(maxsize=512)
def _nominatim(term: str, limit: int):
    r = requests.get(
        NOMINATIM_URL,
        params={"q": term, "format": "jsonv2", "limit": limit, "countrycodes": "in",
                "viewbox": TN_VIEWBOX, "bounded": 1, "addressdetails": 1,
                "accept-language": "en"},
        headers={"User-Agent": "tn-rainfall-downloader"},
        timeout=8,
    )
    r.raise_for_status()
    return r.json()


def _from_nominatim(term: str, limit: int):
    out, seen = [], set()
    for h in _nominatim(term, limit):
        state = h.get("address", {}).get("state")
        if state and state not in ALLOWED_STATES:
            continue
        parts = [x for x in h.get("display_name", "").split(", ") if not x.isdigit() and x != "India"]
        label = ", ".join(parts[:4])
        if not label or label in seen:
            continue
        seen.add(label)
        out.append((label, f"{h['lat']}|{h['lon']}|{label}"))
    return out


def search(term: str, limit: int = 8):
    """Return [(label, 'lat|lon|label'), ...] for the typed text.

    Photon is tried first; if it fails or finds nothing, OpenStreetMap Nominatim is used.
    If both services fail, the error is raised so the app can tell the user.
    """
    term = (term or "").strip().lower()
    if len(term) < 3:
        return []
    try:
        res = _from_photon(term, limit)
    except Exception:
        res = []
    return res or _from_nominatim(term, limit)
