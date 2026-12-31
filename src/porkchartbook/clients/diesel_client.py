"""
diesel_client.py - weekly US on-highway diesel price (no key).

EIA publishes this price and USDA republishes it every Tuesday through its
AgTransport open data API, which is built for programs. EIA's own site and FRED
both refuse automated downloads without a registered API key.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DIESEL_API = "https://agtransport.usda.gov/resource/x88w-atzp.json"
DIESEL_PAGE = "https://agtransport.usda.gov/d/x88w-atzp"
ATTEMPTS = 3
RETRY_SECONDS = 10


def _get(params):
    for attempt in range(ATTEMPTS):
        try:
            req = Request(f"{DIESEL_API}?{urlencode(params)}",
                          headers={"User-Agent": "porkchartbook/1.0"})
            with urlopen(req, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - retried, then raised to the caller
            if attempt + 1 == ATTEMPTS:
                raise
            time.sleep(RETRY_SECONDS * (attempt + 1))


def fetch_diesel(series_id, label):
    """Fetch the full weekly US history as fred_series rows. Raises on failure."""
    records = _get({"region": "US", "$order": "date", "$limit": 50000})
    rows = [{
        "observation_date": record["date"][:10],
        "series_id": series_id,
        "value": float(record["diesel_price"]),
        "series_label": label,
        "source_url": DIESEL_PAGE,
    } for record in records if record.get("date") and record.get("diesel_price")]
    if not rows:
        raise RuntimeError("USDA AgTransport returned no US diesel prices")
    return rows
