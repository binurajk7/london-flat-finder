"""Daily refresh: search each commute station on Rightmove, apply the criteria,
and write data/listings.json for the web page.

    python3 scraper/run.py            # full run
    python3 scraper/run.py --limit 5  # quick test on the first 5 stations
"""
import argparse
import datetime as dt
import html
import json
import math
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
STATIONS_FILE = ROOT / "data" / "stations.json"
LISTINGS_FILE = ROOT / "data" / "listings.json"
CACHE_FILE = ROOT / "data" / "detail_cache.json"

# ---- criteria -------------------------------------------------------------
MAX_PRICE = 2000          # hard budget (pcm)
STRETCH_PRICE = 2100      # 1-bed upper limit (shown under "Over £2,000")
TWO_BED_MAX_PRICE = 2200  # 2-bed flats are included below this
MAX_WALK_MIN = 15
MAX_TRAIN_MIN = 30
MOVE_IN_BY = dt.date(2027, 1, 10)   # available strictly before this date
WALK_KMH = 5.0
STREET_FACTOR = 1.3       # straight line -> walking route
SEARCH_RADIUS_MILES = "1.0"         # Rightmove only accepts fixed radii
GONE_KEEP_DAYS = 3

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
RM = "https://www.rightmove.co.uk"
DELAY_S = 1.0

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9"})


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def fetch(url, params=None):
    for attempt in range(3):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 200:
                time.sleep(DELAY_S)
                return r.text
            log(f"  http {r.status_code} {r.url}")
        except requests.RequestException as e:
            log(f"  error {e}")
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"failed: {url}")


# ---- geometry -------------------------------------------------------------
def km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def walk_min(lat1, lon1, lat2, lon2):
    return km(lat1, lon1, lat2, lon2) * STREET_FACTOR / WALK_KMH * 60


def commute_options(lat, lon, stations):
    """Stations within walking range, best total commute first."""
    opts = {}
    for s in stations:
        w = walk_min(lat, lon, s["lat"], s["lon"])
        if w > MAX_WALK_MIN or s["train_min"] > MAX_TRAIN_MIN:
            continue
        key = s["display"]
        o = {"name": s["display"], "lines": s["lines"], "walk_min": round(w),
             "train_min": s["train_min"], "total_min": round(w) + s["train_min"]}
        if key not in opts or o["total_min"] < opts[key]["total_min"]:
            opts[key] = o
    return sorted(opts.values(), key=lambda o: (o["total_min"], o["walk_min"]))


# ---- text classification --------------------------------------------------
SHARE_RE = re.compile(
    r"\b(flat ?share|house ?share|room in (?:a|an|this|our)|rooms? (?:available|to rent|to let) in|"
    r"shared (?:house|flat|apartment|kitchen)|co-?living|double room|single room|en-?suite room|"
    r"lodger|sharers? only)\b", re.I)
SHORT_LET_RE = re.compile(r"\b(short[- ]?let|short[- ]term|holiday let|serviced apartment|nightly|per night)\b", re.I)
PARKING_RE = re.compile(
    r"\b(allocated (?:car )?parking|off[- ]street parking|secure (?:car )?parking|underground (?:car )?parking|"
    r"private (?:car )?parking|gated parking|residents'? (?:car )?parking|parking space|parking bay|car park|"
    r"garage|driveway|car ?port|parking (?:is )?(?:available|included)|with parking|on-site parking|onsite parking)\b", re.I)
NO_PARKING_RE = re.compile(
    r"\b(no parking|parking (?:is )?not (?:available|included)|car[- ]free|permit parking only|parking zone|"
    r"controlled parking|no allocated parking)\b", re.I)
NOT_A_HOME_RE = re.compile(r"\b(parking space|garage|car ?park|storage unit)s? (?:available|to (?:rent|let)|for rent)\b", re.I)
MIN_PRICE = 900           # below this it's a parking space, room or mis-priced ad


def monthly(price):
    amt = price.get("amount") or 0
    freq = (price.get("frequency") or "monthly").lower()
    if freq == "weekly":
        return round(amt * 52 / 12)
    if freq == "daily":
        return round(amt * 365 / 12)
    if freq in ("yearly", "annual"):
        return round(amt / 12)
    if freq == "quarterly":
        return round(amt / 3)
    return amt


# ---- Rightmove ------------------------------------------------------------
def next_data(page):
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not m:
        raise RuntimeError("no __NEXT_DATA__ on search page (layout changed?)")
    return json.loads(m.group(1))["props"]["pageProps"]["searchResults"]


def search_station(rm_id):
    out, index = [], 0
    while True:
        params = {
            "locationIdentifier": f"STATION^{rm_id}",
            "radius": SEARCH_RADIUS_MILES,
            "maxPrice": TWO_BED_MAX_PRICE,
            "maxBedrooms": 2,
            "sortType": 6,  # newest first
            "includeLetAgreed": "false",
            "letType": "longTerm",
            "dontShow": "houseShare,retirement,student",
            # no furnishTypes filter: it drops "Ask agent" listings that are often furnished
            "index": index,
        }
        sr = next_data(fetch(f"{RM}/property-to-rent/find.html", params))
        props = sr.get("properties") or []
        out.extend(props)
        total = int(sr.get("resultCount") or 0)
        index += 24
        if not props or index >= total or index >= 24 * 42:  # Rightmove caps at 42 pages
            return out


def page_text(page):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    t = html.unescape(re.sub(r"<[^>]+>", "\n", t))
    return [l.strip() for l in t.split("\n") if l.strip()]


def after(lines, label, skip=0):
    """Value following a label in the flattened page text."""
    for i, l in enumerate(lines):
        if l.lower() == label.lower():
            for v in lines[i + 1:i + 8]:
                if v.lower().startswith(("details of how", "read more", "about", "in our glossary")):
                    continue
                if v in ("£",):
                    continue
                if skip:
                    skip -= 1
                    continue
                return v
    return None


def section(lines, start, stop_words):
    try:
        i = lines.index(start)
    except ValueError:
        return []
    out = []
    for l in lines[i + 1:]:
        if l in stop_words:
            break
        out.append(l)
    return out


def listing_details(pid):
    lines = page_text(fetch(f"{RM}/properties/{pid}"))
    parking_field = after(lines, "parking")
    # the PARKING block repeats the glossary text; take the first real value after "in our glossary page."
    for i, l in enumerate(lines):
        if l == "PARKING":
            vals = [v for v in lines[i + 1:i + 10]
                    if not v.lower().startswith(("details of how", "read more", "about", "parking", "in our glossary"))]
            parking_field = vals[0] if vals else None
            break
    return {
        "furnish": after(lines, "Furnish type:"),
        "let_type": after(lines, "Let type:"),
        "min_tenancy": after(lines, "Min. Tenancy:"),
        "available_text": after(lines, "Let available date:"),
        "parking_field": parking_field,
        "features": section(lines, "Key features", {"Summarise property details", "Description"})[:15],
        "description": " ".join(section(lines, "Description", {"Disclaimer", "Read full description", "Brochures"}))[:3000],
    }


# ---- evaluation -----------------------------------------------------------
def evaluate(p, d, stations, today):
    """Return (listing dict, None) if it qualifies, else (None, reason)."""
    lat, lon = p["location"]["latitude"], p["location"]["longitude"]
    commute = commute_options(lat, lon, stations)
    if not commute:
        return None, "too far from a station"

    price = monthly(p["price"])
    beds = p.get("bedrooms") or 0
    if price < MIN_PRICE or price > (TWO_BED_MAX_PRICE if beds == 2 else STRETCH_PRICE):
        return None, "price"
    if (p.get("propertySubType") or "").lower() in ("parking", "garage", "land") or \
            NOT_A_HOME_RE.search((p.get("displayAddress") or "") + " " + (p.get("summary") or "")):
        return None, "not a home"

    text = " ".join([p.get("summary") or "", d.get("description") or "", " ".join(d.get("features") or [])])
    if SHARE_RE.search(p.get("summary") or "") or SHARE_RE.search(" ".join(d.get("features") or [])):
        return None, "house share"
    if SHORT_LET_RE.search(text) or (d.get("let_type") or "").lower().startswith("short"):
        return None, "short let"

    borderline = []
    if beds == 0 or (p.get("propertySubType") or "").lower() == "studio":
        borderline.append("Studio")
    elif beds > 2:
        return None, "beds"

    furnish = (d.get("furnish") or "").strip()
    fl = furnish.lower()
    if fl == "unfurnished":
        return None, "unfurnished"
    if fl in ("furnished",):
        pass
    elif "or unfurnished" in fl or "furnished or" in fl:
        borderline.append("Furnished or unfurnished")
    elif "part" in fl:
        borderline.append("Part furnished")
    elif re.search(r"\bunfurnished\b", text, re.I) and not re.search(r"\b(?<!un)furnished\b", text, re.I):
        return None, "unfurnished"
    elif re.search(r"\b(fully |beautifully |newly |part[- ])?furnished\b", text, re.I):
        furnish = "Furnished (per description)"
        if re.search(r"\bpart[- ]furnished|furnished or unfurnished|unfurnished\b", text, re.I):
            borderline.append("Furnishing unclear")
    else:
        borderline.append("Furnishing not stated")

    avail = p.get("letAvailableDate")
    avail_date = dt.date.fromisoformat(avail[:10]) if avail else None
    if avail_date is None:
        if (d.get("available_text") or "").lower() == "now":
            avail_date = today
        else:
            borderline.append("Move-in date: ask agent")
    if avail_date and avail_date >= MOVE_IN_BY:
        return None, "available too late"

    parking = False
    pf = (d.get("parking_field") or "").strip()
    pfl = pf.lower()
    parking_note = None
    if pf and pfl not in ("ask agent", "no", "none", "no parking", "on street", "permit", "on-street") \
            and not any(w in pfl for w in ("permit", "zone", "disabled", "on street", "on-street")):
        parking, parking_note = True, pf
    m = next((m for m in PARKING_RE.finditer(text)
              if not re.search(r"(on[- ]street|permit|disabled|visitor)\W*\w*\W*$", text[max(0, m.start() - 30):m.start()], re.I)),
             None)
    if not parking and m and not NO_PARKING_RE.search(text):
        parking = True
        s = max(0, m.start() - 40)
        parking_note = "…" + text[s:m.end() + 40].strip() + "…"

    img = (p.get("images") or [{}])[0].get("srcUrl")
    return {
        "id": f"rm-{p['id']}",
        "source": "rightmove",
        "url": f"{RM}/properties/{p['id']}",
        "address": " ".join((p.get("displayAddress") or "").split()),
        "lat": lat, "lon": lon,
        "price_pcm": price,
        "price_display": (p["price"].get("displayPrices") or [{}])[0].get("displayPrice"),
        "beds": beds,
        "type": p.get("propertySubType"),
        "summary": " ".join((p.get("summary") or "").split())[:300],
        "image": img,
        "agent": (p.get("customer") or {}).get("branchDisplayName"),
        "available": avail_date.isoformat() if avail_date else None,
        "furnish": furnish or None,
        "parking": parking,
        "parking_note": parking_note,
        "commute": commute,
        "listed_at": p.get("firstVisibleDate"),
        "update_reason": (p.get("listingUpdate") or {}).get("listingUpdateReason"),
        "borderline": borderline,
        "stretch": price > MAX_PRICE and beds < 2,
    }, None


def display_name(name):
    n = re.sub(r"\s*\((?:London|Kent)\)| Station$| ELL$| LL$| International$", "", name)
    n = re.sub(r"^London (?!Bridge)", "", n)
    return {"King's Cross": "King's Cross St. Pancras", "St Pancras International": "King's Cross St. Pancras"}.get(n, n)


def load_previous():
    try:
        return json.loads(LISTINGS_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"listings": []}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    today = now.date()
    stations = json.loads(STATIONS_FILE.read_text())
    for s in stations:
        s["display"] = display_name(s["name"])

    prev = load_previous()
    prev_by_id = {l["id"]: l for l in prev.get("listings", [])}
    try:
        detail_cache = json.loads(CACHE_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        detail_cache = {}

    rm_ids = []
    for s in stations:
        if s.get("rightmove_id") and s["rightmove_id"] not in rm_ids:
            rm_ids.append(s["rightmove_id"])
    if args.limit:
        rm_ids = rm_ids[:args.limit]

    raw, failed = {}, []
    for n, rid in enumerate(rm_ids, 1):
        try:
            props = search_station(rid)
            for p in props:
                raw[p["id"]] = p
            log(f"[{n}/{len(rm_ids)}] station {rid}: {len(props)} results, {len(raw)} unique so far")
        except Exception as e:  # noqa: BLE001
            failed.append(rid)
            log(f"[{n}/{len(rm_ids)}] station {rid} FAILED: {e}")

    # cheap pre-filter before fetching detail pages
    candidates = []
    for p in raw.values():
        if not p.get("location") or not p["location"].get("latitude"):
            continue
        limit = TWO_BED_MAX_PRICE if p.get("bedrooms") == 2 else STRETCH_PRICE
        if not MIN_PRICE <= monthly(p["price"]) <= limit:
            continue
        if not commute_options(p["location"]["latitude"], p["location"]["longitude"], stations):
            continue
        a = p.get("letAvailableDate")
        if a and dt.date.fromisoformat(a[:10]) >= MOVE_IN_BY:
            continue
        if SHARE_RE.search(p.get("summary") or ""):
            continue
        candidates.append(p)
    log(f"{len(raw)} raw -> {len(candidates)} candidates need details")

    listings, reasons = [], {}
    for n, p in enumerate(candidates, 1):
        key = str(p["id"])
        # re-use cached details unless the listing changed
        cached = detail_cache.get(key)
        if not cached or cached.get("_updated") != p.get("updateDate"):
            try:
                cached = listing_details(p["id"])
                cached["_updated"] = p.get("updateDate")
                detail_cache[key] = cached
            except Exception as e:  # noqa: BLE001
                log(f"  details failed for {key}: {e}")
                cached = {}
        item, why = evaluate(p, cached, stations, today)
        if item:
            old = prev_by_id.get(item["id"])
            item["first_seen"] = old["first_seen"] if old else now.isoformat()
            item["status"] = "active"
            if old and old.get("price_pcm") and old["price_pcm"] != item["price_pcm"]:
                item["previous_price"] = old["price_pcm"]
            elif old and old.get("previous_price"):
                item["previous_price"] = old["previous_price"]
            listings.append(item)
        else:
            reasons[why] = reasons.get(why, 0) + 1
        if n % 50 == 0:
            log(f"  details {n}/{len(candidates)}")
            CACHE_FILE.write_text(json.dumps(detail_cache, ensure_ascii=False))  # survive a timeout
    log(f"kept {len(listings)}; rejected: {reasons}")

    # listings that disappeared: keep as "gone" for a few days (skip if a search failed)
    seen = {l["id"] for l in listings}
    if not failed and not args.limit:
        for old in prev.get("listings", []):
            if old["id"] in seen or old.get("source") != "rightmove":
                continue
            gone_since = old.get("gone_since") or now.isoformat()
            if (now - dt.datetime.fromisoformat(gone_since)).days < GONE_KEEP_DAYS:
                old.update(status="gone", gone_since=gone_since)
                listings.append(old)
    elif failed:
        for old in prev.get("listings", []):
            if old["id"] not in seen and old.get("source") == "rightmove":
                listings.append(old)

    # drop cache entries for listings no longer in search results
    detail_cache = {k: v for k, v in detail_cache.items() if int(k) in raw or f"rm-{k}" in seen}

    out = {
        "generated_at": now.isoformat(),
        "criteria": {
            "max_price": MAX_PRICE, "stretch_price": STRETCH_PRICE, "two_bed_max_price": TWO_BED_MAX_PRICE,
            "max_walk_min": MAX_WALK_MIN, "max_train_min": MAX_TRAIN_MIN,
            "move_in_by": MOVE_IN_BY.isoformat(),
        },
        "sources": {
            "rightmove": {
                "ok": not failed, "stations_searched": len(rm_ids), "stations_failed": len(failed),
                "raw_results": len(raw), "kept": len([l for l in listings if l["status"] == "active"]),
            },
            "zoopla": {"ok": False, "note": "Not enabled — Zoopla blocks automated requests."},
        },
        "listings": listings,
    }
    LISTINGS_FILE.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    CACHE_FILE.write_text(json.dumps(detail_cache, ensure_ascii=False))
    log(f"wrote {LISTINGS_FILE}")
    if len(failed) > len(rm_ids) / 2:
        sys.exit("more than half the station searches failed")


if __name__ == "__main__":
    main()
