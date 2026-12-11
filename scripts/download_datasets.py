"""Download the public sources used by scripts/build_large_dataset.py into data/raw/.

Files already present are kept, so a rebuild uses the same snapshot.
The WA vehicle file is the Kaggle mirror of the Washington State DOL data; when it
is missing, the current official export from data.wa.gov is downloaded instead
(a newer snapshot, so vehicle counts can differ slightly).
Run: python scripts/download_datasets.py
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
AGENT = {"User-Agent": "ABROAD-BBF302E/1.0 (university course project)"}
OVERPASS = "https://overpass-api.de/api/interpreter"

STATIONS_QUERY = """[out:json][timeout:300];
area["ISO3166-1"="TR"][admin_level=2]->.tr;
nwr["amenity"="charging_station"](area.tr);
out center tags;"""

AREAS_QUERY = """[out:json][timeout:600];
area["ISO3166-1"="TR"][admin_level=2]->.tr;
nwr["amenity"="charging_station"](area.tr)->.s;
foreach.s->.e(
  .e out ids;
  (.e; .e >;)->.pts;
  node.pts->.n;
  .n is_in->.a;
  area.a["boundary"="administrative"]["admin_level"~"^(4|6)$"];
  out tags;
);"""

HTTP_SOURCES = {
    "ev_specs_2025.csv": "https://huggingface.co/datasets/UrvishAhir1/Electric-Vehicle-Specs-Dataset-2025/"
                         "resolve/main/electric_vehicles_spec_2025.csv",
    "paloalto_ev_sessions_2011_2020.csv": "https://data.paloalto.gov/datasets/"
                                          "194693-electric-vehicle-charging-station-usage-july-2011-dec-2020.download/",
    "dundee_ev_sessions_2025.csv": "https://www.arcgis.com/sharing/rest/content/items/"
                                   "e185a3a1cfc948a69ada76e950b9d447/data",
    "wa_ev_population.csv": "https://data.wa.gov/api/views/f6w7-q2d2/rows.csv?accessType=DOWNLOAD",
}


def fetch(url: str, data: bytes | None = None, timeout: int = 660) -> bytes:
    """Download one URL.

    Input: URL, optional POST body and timeout in seconds.
    Output: response body.
    """
    request = urllib.request.Request(url, data=data, headers=AGENT)
    # urlopen follows redirects (Palo Alto answers with a signed S3 link).
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def overpass(name: str, query: str) -> None:
    """Run an Overpass query and store the JSON.

    Input: target file name and Overpass QL.
    Output: none. Prints the element count.
    """
    target = RAW / name
    if target.exists():
        print("keep", name)
        return
    body = fetch(OVERPASS, urllib.parse.urlencode({"data": query}).encode())
    target.write_bytes(body)
    print("saved", name, len(json.loads(body)["elements"]), "elements")


def main() -> None:
    """Download every missing source.

    Input: none.
    Output: none.
    """
    RAW.mkdir(parents=True, exist_ok=True)
    overpass("osm_tr_charging_stations.json", STATIONS_QUERY)
    overpass("osm_tr_station_admin_areas.json", AREAS_QUERY)
    for name, url in HTTP_SOURCES.items():
        target = RAW / name
        if target.exists():
            print("keep", name)
            continue
        target.write_bytes(fetch(url))
        print("saved", name, target.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
