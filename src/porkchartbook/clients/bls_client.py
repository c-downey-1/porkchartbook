"""
bls_client.py - BLS average retail prices, from the BLS public API (no key).

BLS is the original publisher of the APU series the chartbook used to read
through FRED. The unregistered API allows 25 requests a day, up to 25 series
per request and 10 years per request. A daily run makes one request.
"""

from __future__ import annotations

import json
import time
from urllib.request import Request, urlopen

BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
MAX_YEARS = 10
ATTEMPTS = 3
RETRY_SECONDS = 10


def _safe_float(value):
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None          # BLS writes "-" for a month it did not publish


def _post(payload):
    body = json.dumps(payload).encode()
    for attempt in range(ATTEMPTS):
        try:
            req = Request(BLS_API, data=body, headers={
                "Content-Type": "application/json",
                "User-Agent": "porkchartbook/1.0",
            })
            with urlopen(req, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - retried, then raised to the caller
            if attempt + 1 == ATTEMPTS:
                raise
            time.sleep(RETRY_SECONDS * (attempt + 1))


def fetch_series(labels, year_from, year_to):
    """Fetch monthly series. ``labels`` maps series_id -> display label.

    Returns {series_id: rows}, with an empty list for a series BLS returned
    nothing for. Raises if a request fails.
    """
    out = {series_id: [] for series_id in labels}
    for start in range(year_from, year_to + 1, MAX_YEARS):
        end = min(start + MAX_YEARS - 1, year_to)
        result = _post({"seriesid": list(labels), "startyear": str(start), "endyear": str(end)})
        if result.get("status") != "REQUEST_SUCCEEDED":
            detail = "; ".join(result.get("message") or []) or result.get("status")
            raise RuntimeError(f"BLS API: {detail}")
        for series in result["Results"]["series"]:
            series_id = series["seriesID"]
            for item in series["data"]:
                month = item["period"][1:]
                if item["period"][:1] != "M" or month == "13":   # M13 = annual average
                    continue
                out[series_id].append({
                    "observation_date": f"{item['year']}-{month}-01",
                    "series_id": series_id,
                    "value": _safe_float(item["value"]),
                    "series_label": labels[series_id],
                    "source_url": f"https://data.bls.gov/timeseries/{series_id}",
                })
    return out
