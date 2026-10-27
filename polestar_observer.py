#!/usr/bin/env python3
"""Poll Polestar UK pre-owned stock and push a notification for matching cars.

Uses the same GraphQL API as https://www.polestar.com/uk/preowned-cars/search-result/polestar-2/
Stdlib only. Configure via environment variables (see README.md).
"""

import base64
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_URL = "https://pc-api.polestar.com/eu-north-1/partner-rm-tool/public/"
DETAIL_URL = "https://www.polestar.com/uk/preowned-cars/product/polestar-2/{id}"
SEARCH_URL = "https://www.polestar.com/uk/preowned-cars/search-result/polestar-2/"

MODEL_CODE = "534"  # Polestar 2
MARKET = "gb"
MODEL_YEARS = [y.strip() for y in os.environ.get("MODEL_YEARS", "2024,2025,2026,2027").split(",")]
MAX_PRICE = int(os.environ.get("MAX_PRICE", "30000"))
# Matched against the motor label shown on the site; codes vary by model year.
MOTOR = os.environ.get("MOTOR", "Long range Single motor")
# "Pilot lite" (code 001276) is a cut-down package; exclude it unless asked.
ALLOW_PILOT_LITE = os.environ.get("ALLOW_PILOT_LITE", "").lower() in ("1", "true", "yes")
PILOT_LITE_CODE = "001276"

# How long to remember a car after it disappears, to spot it coming back.
GONE_RETENTION = timedelta(days=int(os.environ.get("GONE_RETENTION_DAYS", "30")))

STATE_FILE = Path(os.environ.get("STATE_FILE", Path(__file__).with_name("state.json")))
NTFY_URL = os.environ.get("NTFY_URL", "https://ntfy.sh")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC")

QUERY = """
query SearchVehicleAds($modelCode: String!, $market: String!, $offset: Int!, $limit: Int!,
  $sortOrder: SortOrder2!, $sortProperty: SortProperty!,
  $equalFilters: [EqualFilter!], $excludeFilters: [ExcludeFilter!]) {
  searchVehicleAds(modelCode: $modelCode, market: $market, offset: $offset, limit: $limit,
    sortOrder: $sortOrder, sortProperty: $sortProperty,
    equalFilters: $equalFilters, excludeFilters: $excludeFilters) {
    vehicleAds {
      id
      price { retail currency }
      mileageInfo { distance metric }
      partnerLocation { name }
      vehicleDetails {
        modelDetails { modelYear }
        motorInfo { labels { label } }
        exterior { labels { label } }
        plusPackage { code }
        pilotPackage { code }
      }
    }
  }
}
"""


def fetch_all():
    # One request per model year keeps each to a single page, so cars can't be skipped if the
    # ordering shifts between pages (the API errors on a first page of 365+ cars).
    ads = {}
    for year in MODEL_YEARS:
        ads.update((ad["id"], ad) for ad in fetch_year(year))
    return sorted(ads.values(), key=lambda ad: ad["price"]["retail"])


def fetch_year(year, page_size=300):
    ads, offset = [], 0
    while True:
        variables = {
            "modelCode": MODEL_CODE,
            "market": MARKET,
            "offset": offset,
            "limit": page_size,
            "sortOrder": "Ascending",
            "sortProperty": "Price",
            "equalFilters": [{"filterType": "ModelYear", "value": year}],
            "excludeFilters": [{"filterType": "CycleState", "value": "New"}],
        }
        req = urllib.request.Request(
            API_URL,
            data=json.dumps({"query": QUERY, "variables": variables}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.load(resp)
        if body.get("errors"):
            raise RuntimeError(f"GraphQL errors: {body['errors']}")
        page = body["data"]["searchVehicleAds"]["vehicleAds"] or []
        ads.extend(page)
        if len(page) < page_size:
            return ads
        offset += page_size


def matches(ad):
    vd = ad["vehicleDetails"]
    if str(vd["modelDetails"]["modelYear"]) not in MODEL_YEARS:
        return False
    if MOTOR and first_label(vd["motorInfo"]).casefold() != MOTOR.casefold():
        return False
    pilot = vd.get("pilotPackage")
    if not vd.get("plusPackage") or not pilot:
        return False
    return ALLOW_PILOT_LITE or pilot["code"] != PILOT_LITE_CODE


def first_label(obj):
    labels = (obj or {}).get("labels") or []
    return labels[0]["label"] if labels else "?"


def describe(ad):
    vd = ad["vehicleDetails"]
    miles = ad["mileageInfo"]["distance"]
    return (
        f"MY{vd['modelDetails']['modelYear']} · £{ad['price']['retail']:,} · {miles:,} {ad['mileageInfo']['metric']} · "
        f"{first_label(vd['motorInfo'])} · {first_label(vd['exterior'])} · "
        f"{(ad.get('partnerLocation') or {}).get('name', '?')}"
    )


def notify(title, message, click=SEARCH_URL, priority="default"):
    print(f"[notify] {title}: {message}")
    if not NTFY_TOPIC:
        return
    req = urllib.request.Request(
        f"{NTFY_URL}/{urllib.parse.quote(NTFY_TOPIC)}",
        data=message.encode(),
        headers={
            # HTTP headers must be latin-1; ntfy decodes RFC 2047 encoded titles.
            "Title": "=?UTF-8?B?" + base64.b64encode(title.encode()).decode() + "?=",
            "Click": click,
            "Priority": priority,
        },
    )
    urllib.request.urlopen(req, timeout=30).close()


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except FileNotFoundError:
        return None


def summarise(ads, limit=15):
    # ntfy turns messages over 4KB into attachments, so keep the summary short.
    lines = [describe(ad) for ad in ads[:limit]]
    if len(ads) > limit:
        lines.append(f"…and {len(ads) - limit} more")
    return "\n".join(lines) or "No matching cars right now."


def under_cap(ad):
    return ad["price"]["retail"] <= MAX_PRICE


def send_test():
    """Send one alert built from live data, without touching state."""
    if not NTFY_TOPIC:
        sys.exit("error: NTFY_TOPIC is not set")
    ads = [ad for ad in fetch_all() if matches(ad) and under_cap(ad)]
    if ads:
        ad = ads[0]
        notify("🧪 [TEST] New Polestar 2 (Plus + Pilot)", describe(ad), DETAIL_URL.format(id=ad["id"]), "high")
    else:
        notify("🧪 [TEST] Polestar observer", "Notifications work, but nothing matches right now.")


def days_since(iso, now):
    return (now - datetime.fromisoformat(iso)).days


def print_status():
    """Print current matches and recently removed cars from saved state."""
    state = load_state()
    if not state:
        sys.exit("No saved state yet; run without --status first.")
    now = datetime.now(timezone.utc)
    cars = sorted(state["cars"].items(), key=lambda kv: kv[1]["price"])
    listed = [(i, c) for i, c in cars if "gone_since" not in c and c["price"] <= MAX_PRICE]
    gone = [(i, c) for i, c in cars if "gone_since" in c and c["price"] <= MAX_PRICE]
    print(f"Listed ≤ £{MAX_PRICE:,} ({len(listed)}):")
    for car_id, c in listed:
        print(f"  {days_since(c['first_seen'], now):>3}d listed  {c['desc']}\n            {DETAIL_URL.format(id=car_id)}")
    print(f"\nRemoved in the last {GONE_RETENTION.days} days ({len(gone)}):")
    for car_id, c in gone:
        print(f"  {days_since(c['gone_since'], now):>3}d ago     {c['desc']}")


def load_cars(state, now):
    # Older state files stored just {id: price}.
    return {
        car_id: c if isinstance(c, dict) else {"price": c, "first_seen": now}
        for car_id, c in state.get("cars", {}).items()
    }


def main():
    args = sys.argv[1:]
    if "--test" in args:
        return send_test()
    if "--status" in args:
        return print_status()
    # Track every package/year match regardless of price, so a car dropping
    # under the cap is reported as such rather than as a new listing.
    ads = [ad for ad in fetch_all() if matches(ad)]
    config = {"model_years": MODEL_YEARS, "max_price": MAX_PRICE, "motor": MOTOR, "allow_pilot_lite": ALLOW_PILOT_LITE}
    state = load_state()
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec="seconds")

    if state is None or state.get("config") != config:
        # First run, or the search changed: summarise instead of alerting per car.
        affordable = [ad for ad in ads if under_cap(ad)]
        notify(
            f"🚗 Polestar observer: {len(affordable)} matching ≤ £{MAX_PRICE:,}",
            summarise(affordable),
        )
        cars = {}
    else:
        cars = load_cars(state, now_iso)
        for ad in filter(under_cap, ads):
            prev = cars.get(ad["id"])
            price = ad["price"]["retail"]
            url = DETAIL_URL.format(id=ad["id"])
            if prev is None:
                notify("🆕 New Polestar 2 (Plus + Pilot)", describe(ad), url, "high")
            elif "gone_since" in prev:
                change = f" (was £{prev['price']:,})" if prev["price"] != price else ""
                notify(
                    f"🔁 Back on sale after {days_since(prev['gone_since'], now)}d{change}",
                    describe(ad), url, "high",
                )
            elif prev["price"] > MAX_PRICE:
                notify(f"🎯 Now under £{MAX_PRICE:,}: £{prev['price']:,} → £{price:,}", describe(ad), url, "high")
            elif price < prev["price"]:
                notify(f"📉 Price drop: £{prev['price']:,} → £{price:,}", describe(ad), url, "high")

    listed_ids = set()
    for ad in ads:
        listed_ids.add(ad["id"])
        prev = cars.get(ad["id"], {})
        cars[ad["id"]] = {
            "price": ad["price"]["retail"],
            "desc": describe(ad),
            "first_seen": prev.get("first_seen", now_iso),
        }
    for car_id, c in list(cars.items()):
        if car_id in listed_ids:
            continue
        # An empty result is more likely an API hiccup than every car selling at once.
        if "gone_since" not in c and ads and c["price"] <= MAX_PRICE:
            listed_for = f" after {days_since(c['first_seen'], now)}d" if "first_seen" in c else ""
            notify(f"🏁 Sold{listed_for} at £{c['price']:,}", c.get("desc", f"£{c['price']:,}"), priority="high")
        c.setdefault("gone_since", now_iso)
        c.setdefault("desc", f"£{c['price']:,} (details not recorded)")
        if now - datetime.fromisoformat(c["gone_since"]) > GONE_RETENTION:
            del cars[car_id]

    STATE_FILE.write_text(json.dumps({"config": config, "cars": cars}, indent=2, sort_keys=True) + "\n")
    print(f"{len(ads)} matching cars, {sum(map(under_cap, ads))} at or under £{MAX_PRICE:,}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
