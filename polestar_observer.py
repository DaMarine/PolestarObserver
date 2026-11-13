#!/usr/bin/env python3
"""Poll Polestar UK pre-owned stock and push a notification for matching cars.

Uses the same GraphQL API as https://www.polestar.com/uk/preowned-cars/search-result/polestar-2/
Stdlib only. Configure via environment variables (see README.md).
"""

import base64
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API_URL = "https://pc-api.polestar.com/eu-north-1/partner-rm-tool/public/"
DETAIL_URL = "https://www.polestar.com/uk/preowned-cars/product/polestar-2/{id}"
SEARCH_URL = "https://www.polestar.com/uk/preowned-cars/search-result/polestar-2/"

MODEL_CODE = "534"  # Polestar 2
MARKET = "gb"
# The next-generation Polestar 2 (expected as MY2028) may get its own model code, as the Polestar 4 SUV did
# (815, next to the Polestar 4's 814). The site's own script maps each model's URL slug to its code, and lists a
# model before any car is on sale (Polestar 5, 824, had none on 13 Nov 2026), so that table is checked once a day.
# Polestar 2 codes found there are kept in state.json and searched as well.
EXTRA_MODEL_CODES = [c.strip() for c in os.environ.get("MODEL_CODES", "").split(",") if c.strip()]
SITE_URL = "https://www.polestar.com"
UK = ZoneInfo("Europe/London")
# Checked on the first run from 16:55 UK time (GMT or BST), i.e. the 17:00 run.
SITE_CHECK_AFTER = time(16, 55)
# The next generation isn't expected on sale before 2027.
SITE_CHECK_FROM = datetime(2027, 1, 1, tzinfo=UK)
# Any car from this model year on is alerted whatever its motor, packs or price.
NEW_GEN_FROM = int(os.environ.get("NEW_GEN_FROM", "2028"))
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
        packages { labels { label } }
      }
    }
  }
}
"""


def model_codes(state=None):
    """Polestar 2 model codes to search: the current car's, any set in MODEL_CODES, and any the site's model table has added."""
    state = load_state() if state is None else state
    return list(dict.fromkeys([MODEL_CODE, *EXTRA_MODEL_CODES, *((state or {}).get("model_codes") or {})]))


def fetch_all(years=MODEL_YEARS, codes=None):
    # One request per model year keeps each to a single page, so cars can't be skipped if the
    # ordering shifts between pages (the API errors on a first page of 365+ cars).
    ads = {}
    for code in codes or model_codes():
        for year in years:
            ads.update((ad["id"], ad) for ad in fetch_year(year, code))
    return sorted(ads.values(), key=lambda ad: ad["price"]["retail"])


def new_gen_years(now):
    # The API only filters on one model year at a time; a model year can go on sale up to ~18 months early.
    return [str(y) for y in range(NEW_GEN_FROM, max(NEW_GEN_FROM, now.year + 2) + 1)]


def fetch_year(year, code=MODEL_CODE, page_size=300):
    ads, offset = [], 0
    while True:
        variables = {
            "modelCode": code,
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


def packages(ad):
    return [first_label(p) for p in ad["vehicleDetails"].get("packages") or []]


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


def describe_new_gen(ad):
    return describe(ad) + "\n" + (" + ".join(packages(ad)) or "No packs listed")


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


def send_test_new_gen():
    """Send what a next-generation alert looks like, using the newest car on sale."""
    if not NTFY_TOPIC:
        sys.exit("error: NTFY_TOPIC is not set")
    ads = fetch_all([MODEL_YEARS[-1]])
    if not ads:
        return notify("🧪 [TEST] Polestar observer", f"Notifications work, but there's no MY{MODEL_YEARS[-1]} on sale to show.")
    ad = ads[0]
    notify(f"🧪 [TEST] ✨ First sighting: MY{NEW_GEN_FROM}+ Polestar 2", describe_new_gen(ad), DETAIL_URL.format(id=ad["id"]), "urgent")


def fetch_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def site_model_table():
    """The {slug: code} table in the pre-owned site's script, or None if it can't be found there."""
    page = fetch_text(SEARCH_URL)
    script = re.search(r'src="(/preowned-cars/static/index-[^"]+\.js)"', page)
    if not script:
        return None
    # e.g. switch(e){case`polestar-4`:case`polestar-4-coupe`:return`814`;case`polestar-4-suv`:return`815`;...}
    for body in re.findall(r"switch\(\w+\)\{((?:case`[^`]+`:(?:return`\d+`;?)?)+)\}", fetch_text(SITE_URL + script[1])):
        table, slugs = {}, []
        for slug, code in re.findall(r"case`([^`]+)`:(?:return`(\d+)`)?", body):
            slugs.append(slug)
            if code:
                table.update(dict.fromkeys(slugs, code))
                slugs = []
        if "polestar-2" in table:
            return table
    return None


def check_site_models(state, now):
    """Once a day from 16:55 UK time, alert on any change to the site's model code table."""
    local = now.astimezone(UK)
    today = local.date().isoformat()
    if local < SITE_CHECK_FROM or local.time() < SITE_CHECK_AFTER or state.get("site_check") == today:
        return
    # A network error raises and is retried next run; a page without the table is alerted, once a day.
    table = site_model_table()
    state["site_check"] = today
    if table is None:
        notify("⚠️ Polestar observer: model code table not found",
               "The pre-owned site's script no longer has the model code table, so a new Polestar 2 code "
               "won't be spotted until it's fixed.", f"{SITE_URL}/uk/preowned-cars/", "high")
        return
    old = state.get("site_models")
    state["site_models"] = table
    known = model_codes(state)
    codes = state.setdefault("model_codes", {})
    alerted = set()
    for slug, code in table.items():
        if slug.startswith("polestar-2") and code not in known:
            codes[code] = slug
            alerted.add(slug)
            notify(f"🔎 New Polestar 2 model code: {code}", f"The site now maps {slug} to model code {code}. "
                   "It's searched from now on, by the alerts and the market recorder.", priority="urgent")
    if old is None:
        return
    changes = [f"{slug}: {old.get(slug, 'new')} → {table.get(slug, 'removed')}"
               for slug in sorted(old.keys() | table.keys() - alerted) if old.get(slug) != table.get(slug)]
    if changes:
        notify("🔎 Polestar model codes changed", "\n".join(changes), f"{SITE_URL}/uk/preowned-cars/")


def watch_new_gen(state, now, api_ok):
    """Alert on every MY{NEW_GEN_FROM}-on car, whatever its spec or price: new, back, cheaper or gone."""
    now_iso = now.isoformat(timespec="seconds")
    cars = state.setdefault("new_gen", {})
    ads = fetch_all(new_gen_years(now), model_codes(state))
    year = f"MY{NEW_GEN_FROM}+"
    first = not cars
    arrivals = [ad for ad in ads if ad["id"] not in cars]
    if len(arrivals) > 3:
        # A batch at once (e.g. a model code just found): one summary rather than a push per car.
        notify(f"✨ {'First sighting' if first else 'New'}: {len(arrivals)} {year} Polestar 2s",
               summarise(arrivals), priority="urgent")
    for ad in ads:
        prev, price, url = cars.get(ad["id"]), ad["price"]["retail"], DETAIL_URL.format(id=ad["id"])
        if prev is None:
            if len(arrivals) <= 3:
                notify(f"✨ {'First sighting' if first else 'New'}: {year} Polestar 2", describe_new_gen(ad), url, "urgent")
        elif "gone_since" in prev:
            change = f" (was £{prev['price']:,})" if prev["price"] != price else ""
            notify(f"✨🔁 {year} back on sale after {days_since(prev['gone_since'], now)}d{change}", describe_new_gen(ad), url, "high")
        elif price < prev["price"]:
            notify(f"✨📉 {year} price drop: £{prev['price']:,} → £{price:,}", describe_new_gen(ad), url, "high")
        cars[ad["id"]] = {"price": price, "desc": describe(ad), "first_seen": (prev or {}).get("first_seen", now_iso)}
    listed_ids = {ad["id"] for ad in ads}
    for car_id, c in list(cars.items()):
        if car_id in listed_ids:
            continue
        # These searches are often empty, so only trust a disappearance when the main search worked.
        if "gone_since" not in c and api_ok:
            notify(f"✨🏁 {year} gone after {days_since(c['first_seen'], now)}d at £{c['price']:,}", c["desc"])
            c["gone_since"] = now_iso
        if "gone_since" in c and now - datetime.fromisoformat(c["gone_since"]) > GONE_RETENTION:
            del cars[car_id]
    return ads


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
    new_gen = sorted(state.get("new_gen", {}).items(), key=lambda kv: kv[1]["price"])
    print(f"\nMY{NEW_GEN_FROM}+ seen, any spec ({len(new_gen)}):")
    for car_id, c in new_gen:
        when = f"gone {days_since(c['gone_since'], now)}d" if "gone_since" in c else f"{days_since(c['first_seen'], now)}d listed"
        print(f"  {when:>11}  {c['desc']}\n            {DETAIL_URL.format(id=car_id)}")
    print(f"\nModel codes searched: {', '.join(model_codes(state))}")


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
    if "--test-new-gen" in args:
        return send_test_new_gen()
    config = {"model_years": MODEL_YEARS, "max_price": MAX_PRICE, "motor": MOTOR, "allow_pilot_lite": ALLOW_PILOT_LITE}
    state = load_state()
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat(timespec="seconds")
    # Kept across search changes, unlike the matching cars.
    extra = {k: v for k, v in (state or {}).items() if k in ("model_codes", "site_models", "site_check", "new_gen")}
    try:
        check_site_models(extra, now)
    except Exception as exc:
        # A failed check shouldn't stop the alerts; it's retried next run.
        print(f"model code check failed: {exc}", file=sys.stderr)
    # Track every package/year match regardless of price, so a car dropping
    # under the cap is reported as such rather than as a new listing.
    all_ads = fetch_all(codes=model_codes(extra))
    ads = [ad for ad in all_ads if matches(ad)]
    new_gen = watch_new_gen(extra, now, bool(all_ads))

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

    STATE_FILE.write_text(json.dumps({"config": config, "cars": cars, **extra}, indent=2, sort_keys=True) + "\n")
    print(f"{len(ads)} matching cars, {sum(map(under_cap, ads))} at or under £{MAX_PRICE:,}, {len(new_gen)} MY{NEW_GEN_FROM}+")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
