"""
wasde_client.py — USDA WASDE pork forecasts (production, exports, hog price).

Source (keyless, no login):
  https://www.usda.gov/oce/commodity/wasde/wasde<MMYY>v2.txt

The fixed-width WASDE text release carries every series we need in two tables:

  * "U.S. Meats Supply and Use" (Million Pounds) — the Pork block gives forecast
    Production (col 1 after the month label) and Exports (col 4) for the current
    and next marketing years, with both the current-month and prior-month
    vintage rows.
  * "U.S. Quarterly Prices for Animal Products" (Dol./cwt) — the
    "Barrows and gilts" column gives the forecast national hog price; the annual
    "<Mon>Proj." line is the current-vintage annual figure per marketing year.

Only the current and previous month are hosted at this path, which is all a
daily-refresh dashboard needs (each file already carries current + next
marketing year). WASDE releases monthly (~9th–12th); the daily job just attempts
the current-month file and falls back to the previous month.
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .. import fetch_issues


BASE_URL = "https://www.usda.gov/oce/commodity/wasde"

# USDA dropped the version suffix sometime after the June 2026 report: the
# current files are plain wasde<MMYY>.txt and every suffixed name now 404s,
# including previously-fetched ones. Try bare first, then the old v2/v1/v3
# spellings so older vintages still resolve.
VERSIONS = ("", "v2", "v1", "v3")

# Commodity headers that mark the end of the Pork block in the meats table.
_MEATS_STOP = {"TotalRed", "Meat5/", "Beef", "Broiler", "Turkey", "Lamb", "Veal"}
_YEAR_RE = re.compile(r"^(\d{4})\b")


def _request_text(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/plain"})
    with urlopen(request, timeout=90) as response:
        return response.read().decode("latin-1", "replace")


def _safe_float(token):
    if token is None:
        return None
    token = token.strip().replace(",", "")
    if token in ("", "NA", "-", "*"):
        return None
    try:
        return float(token)
    except ValueError:
        return None


def _candidate_files(today=None):
    """Yield (url, report_month_iso, month_abbr) for the current and previous
    month, each with the unsuffixed and legacy v2/v1/v3 spellings."""
    today = today or date.today()
    year, month = today.year, today.month
    for _ in range(2):  # current month, then previous
        mmyy = f"{month:02d}{year % 100:02d}"
        abbr = calendar.month_abbr[month]  # e.g. "Jun"
        iso = f"{year:04d}-{month:02d}"
        for version in VERSIONS:
            yield f"{BASE_URL}/wasde{mmyy}{version}.txt", iso, abbr
        month -= 1
        if month == 0:
            month, year = 12, year - 1


def fetch_latest_text(today=None):
    """Download the most recent available WASDE text file.

    Returns (text, report_month_iso, month_abbr, url), or (None, ...) if nothing
    could be fetched.
    """
    for url, iso, abbr in _candidate_files(today):
        try:
            text = _request_text(url)
        except HTTPError as exc:
            if exc.code == 404:
                continue
            raise
        except (URLError, TimeoutError):
            continue
        if text and "U.S. Meats Supply and Use" in text:
            print(f"  [WASDE] Using {url} (vintage {iso})")
            return text, iso, abbr, url
    print("  [WASDE] No current/previous-month file could be fetched")
    fetch_issues.record("WASDE", "no current or previous-month file could be fetched")
    return None, None, None, None


def _parse_meats_pork(lines, month_abbr):
    """Return {marketing_year: {"production": x, "exports": y, "kind": ...}}.

    Within each marketing year, the current-month vintage row (month_abbr) wins;
    the actual/estimate year carries its values on the year line itself.
    """
    out = {}
    in_section = in_pork = False
    cur_year = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("U.S. Meats Supply and Use"):
            in_section = True
            continue
        if not in_section:
            continue
        if not in_pork:
            if stripped == "Pork":
                in_pork = True
            continue
        toks = stripped.split()
        if not toks:
            continue
        if toks[0] in _MEATS_STOP:
            break
        year_match = _YEAR_RE.match(stripped)
        if year_match:
            cur_year = int(year_match.group(1))
            nums = [t for t in toks[1:] if t != "Proj."]
            # An actual/estimate year (no "Proj.") carries its 8 values inline.
            if len(nums) >= 8 and _safe_float(nums[0]) is not None:
                out[cur_year] = {
                    "production": _safe_float(nums[1]),
                    "exports": _safe_float(nums[4]),
                    "kind": "estimate",
                }
            continue
        if cur_year is not None and toks[0] == month_abbr:
            nums = toks[1:]
            if len(nums) >= 8:
                out[cur_year] = {
                    "production": _safe_float(nums[1]),
                    "exports": _safe_float(nums[4]),
                    "kind": "forecast",
                }
    return out


def _parse_hog_price(lines, month_abbr):
    """Return {marketing_year: (hog_price_dol_cwt, kind)} from the quarterly-prices
    table. The current-vintage annual "<Mon>Proj." line is the forecast; the
    "Annual" line is the actual for a completed year ("Barrows and gilts" col)."""
    proj_label = f"{month_abbr}Proj."
    out = {}
    in_section = False
    cur_year = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("U.S. Quarterly Prices for Animal Products"):
            in_section = True
            continue
        if not in_section:
            continue
        if stripped.startswith("WASDE") or stripped.startswith("U.S. Meats Supply"):
            break  # past the table
        toks = stripped.split()
        if not toks:
            continue
        if re.fullmatch(r"\d{4}", toks[0]):
            cur_year = int(toks[0])
            continue
        if cur_year is None or len(toks) < 3:
            continue
        # cols after the label: Steers, Barrows and gilts, Broilers, ...
        if toks[0] == proj_label:
            out[cur_year] = (_safe_float(toks[2]), "forecast")
        elif toks[0] == "Annual" and cur_year not in out:
            out[cur_year] = (_safe_float(toks[2]), "estimate")
    return out


_ROMAN_TO_Q = {"I": "Q1", "II": "Q2", "III": "Q3", "IV": "Q4"}
# Match a quarter label like "II" or "III*" (the * marks a forecast quarter).
_QUARTER_RE = re.compile(r"(IV|III|II|I)(\*?)$")


def _parse_quarterly_table(lines, header, col_idx):
    """Parse a WASDE quarterly table (pork column at token col_idx after the
    quarter label). Returns [(year, 'Q#', value, kind)], kind 'forecast' if the
    quarter label carries a '*'. Annual rows (Annual/<Mon>Proj.) are skipped."""
    out = []
    in_section = False
    cur_year = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(header):
            in_section = True
            continue
        if not in_section:
            continue
        if stripped.startswith("====") or not stripped:
            continue
        # The next table's "U.S. ..." banner (or the WASDE footer) ends this one.
        if stripped.startswith("WASDE") or stripped.startswith("U.S."):
            break
        toks = stripped.split()
        if re.fullmatch(r"\d{4}", toks[0]):
            cur_year = int(toks[0])
            continue
        match = _QUARTER_RE.fullmatch(toks[0])
        if match and cur_year is not None and len(toks) > col_idx:
            value = _safe_float(toks[col_idx])
            if value is not None:
                kind = "forecast" if match.group(2) else "estimate"
                out.append((cur_year, _ROMAN_TO_Q[match.group(1)], value, kind))
    return out


def fetch_wasde_rows(today=None):
    """Fetch the latest WASDE once and parse pork forecasts. Returns
    (annual_rows, quarterly_rows) for db.upsert_rows into wasde_forecasts and
    wasde_quarterly respectively. Returns ([], []) on fetch failure."""
    text, iso, abbr, url = fetch_latest_text(today)
    if not text:
        return [], []
    lines = text.splitlines()
    meats = _parse_meats_pork(lines, abbr)
    prices = _parse_hog_price(lines, abbr)

    annual = []
    for year, vals in meats.items():
        for metric, key, unit in (
            ("pork_production", "production", "million lb"),
            ("pork_exports", "exports", "million lb"),
        ):
            value = vals.get(key)
            if value is None:
                continue
            annual.append({
                "report_month": iso, "marketing_year": year, "metric": metric,
                "value": value, "unit": unit,
                "vintage_kind": vals.get("kind", "forecast"), "source_url": url,
            })
    for year, (price, kind) in prices.items():
        if price is None:
            continue
        annual.append({
            "report_month": iso, "marketing_year": year, "metric": "hog_price",
            "value": price, "unit": "$/cwt", "vintage_kind": kind, "source_url": url,
        })

    # Quarterly: commercial pork production (Pork col) and the Barrows & Gilts
    # national-base price (Barrows-and-gilts col); both sit at token index 2.
    quarterly = []
    quarterly_specs = [
        ("U.S. Quarterly Animal Product Production", 2, "pork_production", "million lb"),
        ("U.S. Quarterly Prices for Animal Products", 2, "hog_price", "$/cwt"),
    ]
    for header, col_idx, metric, unit in quarterly_specs:
        for year, quarter, value, kind in _parse_quarterly_table(lines, header, col_idx):
            quarterly.append({
                "report_month": iso, "marketing_year": year, "quarter": quarter,
                "metric": metric, "value": value, "unit": unit,
                "vintage_kind": kind, "source_url": url,
            })

    print(f"  [WASDE] Parsed {len(annual)} annual + {len(quarterly)} quarterly rows (vintage {iso})")
    return annual, quarterly


def fetch_forecast_rows(today=None):
    """Back-compat: return only the annual forecast rows."""
    annual, _quarterly = fetch_wasde_rows(today)
    return annual
