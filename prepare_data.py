"""One-time data preparation: all-India IMD 0.25 deg daily rainfall -> one compact NetCDF.

Reads the yearly IMD files already on your disk (data/raw/rain/<year>.grd), so nothing
is downloaded, and writes data/india_rain.nc, which the app uses.

    python prepare_data.py --start 1925 --end 2025

It writes one year at a time, so memory use stays small (about 100 MB).
The file also stores, for every grid, the number of days with data ("valid_days"),
so the app does not have to scan the whole file at start-up.
"""
import argparse
from pathlib import Path

import imdlib as imd
import netCDF4 as nc
import numpy as np

BASE = Path(__file__).parent / "data"
RAW = BASE / "raw"
OUT = BASE / "india_rain.nc"
CHUNK_T = 3660   # ~10 years per chunk; spatial chunks are small so one grid is read quickly


def load_year(year: int):
    """One year of daily rainfall as a DataArray (time, lat, lon), missing = NaN."""
    data = imd.open_data("rain", year, year, fn_format="yearwise", file_dir=str(RAW))
    ds = data.get_xarray()
    var = "rain" if "rain" in ds else list(ds.data_vars)[0]
    da = ds[var].transpose("time", "lat", "lon").sortby("lat").sortby("lon")
    return da.where(da >= 0).astype(np.float32).load()   # -999 -> NaN


def main(start: int, end: int, out: Path = OUT):
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    first = load_year(start)
    lat = np.round(first["lat"].values.astype("float64"), 4)
    lon = np.round(first["lon"].values.astype("float64"), 4)
    valid = np.zeros((lat.size, lon.size), dtype="int32")
    t0 = np.datetime64(f"{start}-01-01")
    n = 0
    with nc.Dataset(tmp, "w", format="NETCDF4") as f:
        f.createDimension("time", None)
        f.createDimension("lat", lat.size)
        f.createDimension("lon", lon.size)
        v = f.createVariable("lat", "f8", ("lat",)); v[:] = lat; v.units = "degrees_north"
        v = f.createVariable("lon", "f8", ("lon",)); v[:] = lon; v.units = "degrees_east"
        vt = f.createVariable("time", "i4", ("time",))
        vt.units = f"days since {start}-01-01 00:00:00"
        vt.calendar = "standard"
        vr = f.createVariable("rain", "f4", ("time", "lat", "lon"), zlib=True, complevel=4,
                              shuffle=True, chunksizes=(CHUNK_T, 4, 4))
        vr.units = "mm"
        f.title = "IMD 0.25 deg gridded daily rainfall - India"

        for y in range(start, end + 1):
            da = first if y == start else load_year(y)
            if da.shape[1:] != (lat.size, lon.size):
                raise RuntimeError(f"{y}: grid shape {da.shape[1:]} differs from {start}")
            vals = da.values
            k = vals.shape[0]
            days = ((da["time"].values.astype("datetime64[D]") - t0)
                    / np.timedelta64(1, "D")).astype("int32")
            vt[n:n + k] = days
            vr[n:n + k, :, :] = vals
            valid += np.isfinite(vals).sum(axis=0).astype("int32")
            n += k
            print(f"{y}: done ({k} days)", flush=True)

        vv = f.createVariable("valid_days", "i4", ("lat", "lon"), zlib=True)
        vv[:] = valid
        vv.long_name = "number of days with data"

    tmp.replace(out)
    land = int((valid > 0).sum())
    print(f"\nSaved {out}  size={out.stat().st_size / 1e6:.0f} MB  grid={lat.size}x{lon.size}  "
          f"grids with data={land}  days={n}  years={start}-{end}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=1925)
    ap.add_argument("--end", type=int, required=True)
    a = ap.parse_args()
    main(a.start, a.end)
