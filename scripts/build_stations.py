"""One-off: build data/stations.json — every station with a direct (no change)
train to London Bridge within MAX_TRAIN_MIN, plus its Rightmove location id.

Re-run only if you want to change the line list or time limit:
    python3 scripts/build_stations.py
"""
import json
import math
import sys
import time
from pathlib import Path

import requests

LINES = ["jubilee", "northern", "thameslink", "southeastern", "southern"]
MAX_TRAIN_MIN = 30
LONDON_BRIDGE = (51.5052, -0.0864)
PREFILTER_KM = 22  # skip stops obviously too far to be ≤30 min
TFL = "https://api.tfl.gov.uk"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
OUT = Path(__file__).resolve().parent.parent / "data" / "stations.json"


def km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def get(url, **params):
    for attempt in range(4):
        r = requests.get(url, params=params, headers=UA, timeout=30)
        if r.status_code == 429:
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code in (200, 300):
            return r.json()
        time.sleep(2)
    raise RuntimeError(f"{url} -> {r.status_code}")


def candidate_stops():
    stops = {}
    for line in LINES:
        for sp in get(f"{TFL}/Line/{line}/StopPoints"):
            if sp["id"] == "HUBLBG" or "London Bridge" in sp["commonName"]:
                continue
            if km((sp["lat"], sp["lon"]), LONDON_BRIDGE) > PREFILTER_KM:
                continue
            stops.setdefault(sp["id"], sp)
    return list(stops.values())


def direct_ride(stop_id):
    """Typical single-train ride to London Bridge in the weekday morning peak.

    Samples three departure windows and keeps only journeys that board at this
    very station (no walk to another station) with one vehicle, no changes.
    Returns (median_minutes, lines) or None if there are fewer than 3 such trains.
    """
    rides = {}
    for t in ("0745", "0815", "0845"):
        data = get(
            f"{TFL}/Journey/JourneyResults/{stop_id}/to/1000139",  # 1000139 = London Bridge ICS (tube + rail)
            date="20270105", time=t, timeIs="Departing",
            mode="tube,national-rail,walking", journeyPreference="leasttime",
        )
        for j in data.get("journeys", []):
            legs = j["legs"]
            vehicles = [l for l in legs if l["mode"]["id"] != "walking"]
            walk = sum(l["duration"] for l in legs if l["mode"]["id"] == "walking")
            if len(vehicles) != 1 or walk > 2:
                continue
            leg = vehicles[0]
            line_ids = {o.get("lineIdentifier", {}).get("id") for o in leg.get("routeOptions", [])}
            if not line_ids & set(LINES):
                continue
            rides[leg["departureTime"]] = (leg["duration"], line_ids & set(LINES))
    if len(rides) < 3:
        return None
    mins = sorted(d for d, _ in rides.values())
    lines = sorted(set().union(*(l for _, l in rides.values())))
    return mins[len(mins) // 2], lines


RM_OVERRIDES = {"Elephant & Castle": ("3197", "Elephant & Castle Station"),
                "St Johns (London)": ("8624", "St. John's Station")}


def rightmove_station_id(name):
    for k, v in RM_OVERRIDES.items():
        if name.startswith(k):
            return v
    base = name
    for junk in (" Underground Station", " Rail Station", " Station", " International", " ELL", " LL"):
        base = base.replace(junk, "")
    base = base.split("(")[0].strip()
    tries = [base, base.replace("&", "and"), base.replace("St.", "St").replace("'", ""),
             base.replace("London ", "", 1), base.replace("London ", "", 1).replace("'", "")]
    for q in dict.fromkeys(tries):
        r = requests.get("https://los.rightmove.co.uk/typeahead",
                         params={"query": q, "limit": 10, "exclude": "STREET"}, headers=UA, timeout=30)
        for m in r.json().get("matches", []):
            if m["type"] == "STATION":
                return m["id"], m["displayName"]
    return None, None


def main():
    cands = candidate_stops()
    print(f"{len(cands)} candidate stops", file=sys.stderr)
    stations = []
    for sp in sorted(cands, key=lambda s: km((s["lat"], s["lon"]), LONDON_BRIDGE)):
        try:
            ride = direct_ride(sp["id"])
        except Exception as e:  # noqa: BLE001
            print(f"  ! {sp['commonName']}: {e}", file=sys.stderr)
            continue
        if not ride or ride[0] > MAX_TRAIN_MIN:
            print(f"  - {sp['commonName']}: {ride}", file=sys.stderr)
            continue
        rm_id, rm_name = rightmove_station_id(sp["commonName"])
        print(f"  + {sp['commonName']}: {ride[0]} min {ride[1]} -> RM {rm_id} {rm_name}", file=sys.stderr)
        stations.append({
            "name": sp["commonName"].replace(" Underground Station", "").replace(" Rail Station", ""),
            "tfl_id": sp["id"], "lat": sp["lat"], "lon": sp["lon"],
            "train_min": ride[0], "lines": ride[1],
            "rightmove_id": rm_id, "rightmove_name": rm_name,
        })
        time.sleep(0.3)
    # merge tube/rail stops that are the same place (e.g. Clapham Junction-style duplicates)
    OUT.write_text(json.dumps(stations, indent=1))
    print(f"wrote {len(stations)} stations", file=sys.stderr)


if __name__ == "__main__":
    main()
