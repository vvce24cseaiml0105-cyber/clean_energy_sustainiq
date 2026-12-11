"""Constants, emission factors, prices and the hour-of-day grid-carbon profile.

Everything a judge or auditor may question lives here, in one place, with its source.
"""
import numpy as np

APP_NAME = "SatyaLedger"
METHOD_VERSION = "satya-method-1.0"

# CEA CO2 Baseline Database - weighted average emission factor of the Indian grid (t CO2 / MWh = kg / kWh)
CEA_FACTORS = {"FY22-23": 0.7167, "FY23-24": 0.727, "FY24-25": 0.710, "FY25-26": 0.675}
DEFAULT_FY = "FY25-26"

DIESEL_KG_CO2_PER_L = 2.68      # IPCC 2006 stationary combustion, diesel
DIESEL_KWH_PER_L = 3.57         # typical DG set specific output (kWh per litre)
THERMAL_T_PER_MWH = 0.97        # coal / lignite fleet
GAS_T_PER_MWH = 0.45            # gas fleet

# Editable prices (assumptions - shown with an "assumption" tag in the UI)
DEFAULT_PRICES = {
    "grid_per_kwh": 8.5,
    "solar_ipp_per_kwh": 6.2,
    "export_credit_per_kwh": 3.5,
    "diesel_per_l": 90.0,
    "battery_per_kwh": 20000.0,
    "efficiency_per_kwh_yr": 15.0,
    "green_power_premium_per_kwh": 0.75,
}

# Grid-India style hour-of-day generation mix (share of all-India generation, illustrative profile
# shaped like Grid-India daily PSP reports: solar pushes coal down at noon, evening peak is coal-heavy).
# Replace with the actual daily PSP / hourly generation data for production.
_THERMAL = np.array([0.74, 0.74, 0.745, 0.745, 0.75, 0.75, 0.74, 0.70, 0.65, 0.61, 0.58, 0.565,
                     0.56, 0.565, 0.58, 0.61, 0.66, 0.71, 0.76, 0.78, 0.785, 0.78, 0.77, 0.755])
_GAS = np.array([0.020, 0.020, 0.020, 0.020, 0.020, 0.020, 0.022, 0.025, 0.025, 0.022, 0.020, 0.020,
                 0.020, 0.020, 0.020, 0.022, 0.026, 0.032, 0.040, 0.042, 0.040, 0.035, 0.028, 0.022])
GRID_MIX_SOURCE = "Grid-India hour-of-day mix profile (illustrative; plug in daily PSP data)"


def hourly_factor_profile(fy=DEFAULT_FY):
    """24 hourly grid factors (kg/kWh) whose average equals the CEA annual factor."""
    raw = _THERMAL * THERMAL_T_PER_MWH + _GAS * GAS_T_PER_MWH
    return raw / raw.mean() * CEA_FACTORS[fy]


def fy_hours(fy=DEFAULT_FY):
    """All hours of an Indian financial year (Apr 1 - Mar 31), as pandas DatetimeIndex."""
    import pandas as pd
    start_year = 2000 + int(fy[2:4])
    return pd.date_range(f"{start_year}-04-01 00:00", f"{start_year + 1}-03-31 23:00", freq="h")


# Source intervals each meter is expected to report (rows per hour) - used to detect partial hours
EXPECTED_ROWS = {"solar": 4, "grid": 2}
MATERIALITY_THRESHOLD = 0.05
BILL_TOLERANCE = 0.02
EXPORT_WARN = 0.10
BATTERY_RESERVE = 0.40
