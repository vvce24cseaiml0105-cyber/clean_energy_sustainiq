"""Sun position and clear-sky irradiance: pvlib when installed, a closed-form fallback otherwise."""
import numpy as np
import pandas as pd

try:
    import pvlib  # noqa
    HAVE_PVLIB = True
except Exception:  # pragma: no cover
    HAVE_PVLIB = False

TZ = "Asia/Kolkata"


def _fallback_elevation(times, lat, lon):
    doy = times.dayofyear.values
    hr = times.hour.values + times.minute.values / 60.0
    g = 2 * np.pi / 365 * (doy - 1 + (hr - 12) / 24)
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g)
                    - 0.040849 * np.sin(2 * g))
    solar_time = hr * 60 + eqt + 4 * lon - 60 * 5.5
    ha = np.radians(solar_time / 4 - 180)
    la = np.radians(lat)
    cosz = np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha)
    return np.degrees(np.arcsin(np.clip(cosz, -1, 1)))


def elevation(times, lat, lon):
    """Solar elevation (deg) at the *middle* of each interval start time given (naive IST)."""
    times = pd.DatetimeIndex(times)
    if HAVE_PVLIB:
        sp = pvlib.solarposition.get_solarposition(times.tz_localize(TZ), lat, lon)
        return sp["apparent_elevation"].values
    return _fallback_elevation(times, lat, lon)


def clearsky_ghi(times, lat, lon):
    """Clear-sky global horizontal irradiance W/m2 (pvlib Ineichen, else Haurwitz)."""
    times = pd.DatetimeIndex(times)
    if HAVE_PVLIB:
        loc = pvlib.location.Location(lat, lon, tz=TZ)
        cs = loc.get_clearsky(times.tz_localize(TZ), model="ineichen")
        return np.nan_to_num(cs["ghi"].values)
    el = _fallback_elevation(times, lat, lon)
    cosz = np.sin(np.radians(np.clip(el, 0, 90)))
    return np.where(el > 0, 1098 * cosz * np.exp(-0.059 / np.maximum(cosz, 1e-3)), 0.0)


def hourly_mid(times):
    return pd.DatetimeIndex(times) + pd.Timedelta(minutes=30)
