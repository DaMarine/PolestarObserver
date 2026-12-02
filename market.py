#!/usr/bin/env python3
"""Record the whole UK pre-owned Polestar 2 market over time, and chart it.

  python3 market.py record              # fetch every used Polestar 2 and update market.json
  python3 market.py report [out.html]   # write a self-contained dashboard (default market.html)

`record` is meant to run from cron (hourly is plenty). It keeps every car it has
ever seen, with its price history and when it appeared/disappeared, so the
report can show time-to-sell and price cuts as history builds up. Stdlib only.
"""

import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from polestar_observer import API_URL, DETAIL_URL, MARKET, OFFERS_URL, PILOT_LITE_CODE, load_state, model_codes

HERE = Path(__file__).parent
MARKET_FILE = Path(os.environ.get("MARKET_FILE", HERE / "market.json"))
TEMPLATE = HERE / "market_report.html"

_F = "{ code labels { label } }"
QUERY = f"""
query SearchVehicleAds($modelCode: String!, $market: String!, $offset: Int!, $limit: Int!,
  $excludeFilters: [ExcludeFilter!]) {{
  searchVehicleAds(modelCode: $modelCode, market: $market, offset: $offset, limit: $limit,
    sortOrder: Ascending, sortProperty: Price, excludeFilters: $excludeFilters) {{
    vehicleAds {{
      id publishedDate firstTimeRegistration warrantyUntil versionTimestamp arrivalDateAtCompound vatDeductible
      deliveryDate internalReference created factoryCompleteDate isPrivatelyTraded
      price {{ retail dealer }}
      mileageInfo {{ distance }}
      partnerLocation {{ name organizationNumber isInternalPartner }}
      handoverLocation {{ name }}
      statusInfo {{ status orderFlow statusHistory {{ status statusDate }} }}
      vehicleDetails {{
        vin registrationNumber
        modelDetails {{ modelYear code }}
        motorInfo {{ labels {{ label }} }}
        drivetrainInfo {{ label }}
        batteryCapacityInfo {{ label }}
        batteryStateOfHealthValue
        previousOwners accidentFree performanceOptimized
        exterior {_F} interior {_F} wheels {_F}
        plusPackage {{ code }} pilotPackage {{ code }}
        packages {_F}
        singleOptions {{ code labels {{ label }} }}
      }}
    }}
  }}
}}
"""


def fetch_all():
    # Includes any Polestar 2 model code the observer's daily check of the site's model table has found (the next generation may get its own).
    ads = {}
    for code in model_codes():
        ads.update((ad["id"], ad) for ad in fetch_code(code))
    return list(ads.values())


def fetch_code(code, page_size=250):
    # The API errors (INTERNAL_SERVER_ERROR) on a first page of 365+ cars, so page in smaller
    # chunks and drop any car repeated across pages if the price ordering shifts in between.
    ads, offset = {}, 0
    while True:
        variables = {
            "modelCode": code,
            "market": MARKET,
            "offset": offset,
            "limit": page_size,
            "excludeFilters": [{"filterType": "CycleState", "value": "New"}],
        }
        req = urllib.request.Request(
            API_URL,
            data=json.dumps({"query": QUERY, "variables": variables}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.load(resp)
        if body.get("errors"):
            raise RuntimeError(f"GraphQL errors: {body['errors']}")
        page = body["data"]["searchVehicleAds"]["vehicleAds"] or []
        ads.update((ad["id"], ad) for ad in page)
        if len(page) < page_size:
            return list(ads.values())
        offset += page_size


def label(obj):
    labels = (obj or {}).get("labels") or []
    return labels[0]["label"] if labels else None


def first(items):
    return (items or [{}])[0].get("label")


def dealer_note(reference):
    """The dealer's free-text stock note after the registration plate, e.g. "bradley demo"."""
    return re.sub(r"^\s*[A-Z]{2}\d{2}\s?[A-Z]{3}\s*-?\s*", "", reference or "", flags=re.I).strip(" ()") or None


def history_tag(note):
    """Pick ex-demo / service-loan cars out of the dealer's stock note."""
    note = (note or "").lower()
    if "demo" in note:
        return "ex-demo"
    if "loan" in note or "service" in note:
        return "service loan"
    return None


def car_details(ad):
    """The parts of a listing that describe the car, as stored in market.json."""
    vd = ad["vehicleDetails"]
    pilot = (vd.get("pilotPackage") or {}).get("code")
    battery = first(vd.get("batteryCapacityInfo")) or ""
    history = ad["statusInfo"].get("statusHistory") or []
    published = [h["statusDate"] for h in history if h["status"] == "Published"]
    statuses = [h["status"] for h in history] + [ad["statusInfo"].get("status")]
    note = dealer_note(ad.get("internalReference"))
    kwh = next((int(w) for w in battery.replace(",", " ").split() if w.isdigit() and 40 < int(w) < 150), None)
    return {
        # Stays with the car if a dealer deletes the ad and creates a new one.
        "vin": vd.get("vin"),
        # The plate's age identifier is a check on firstTimeRegistration, which is sometimes
        # dated before the plate could have been issued (booked as sold in Aug, plated in Sep).
        "plate": (vd.get("registrationNumber") or "").upper().replace(" ", "") or None,
        "model_year": vd["modelDetails"]["modelYear"],
        "model_code": vd["modelDetails"].get("code"),
        "motor": label(vd["motorInfo"]),
        "drivetrain": first(vd.get("drivetrainInfo")),
        "battery_kwh": kwh,
        "exterior": label(vd.get("exterior")),
        "interior": label(vd.get("interior")),
        "wheels": label(vd.get("wheels")),
        "packages": sorted({label(p) for p in vd.get("packages") or []} - {None}),
        "plus": bool(vd.get("plusPackage")),
        "pilot": bool(pilot) and pilot != PILOT_LITE_CODE,
        "pilot_lite": pilot == PILOT_LITE_CODE,
        "options": sorted({label(o) for o in vd.get("singleOptions") or []} - {None}),
        "battery_health": vd.get("batteryStateOfHealthValue"),
        "previous_owners": vd.get("previousOwners"),
        "registered": ad.get("firstTimeRegistration"),
        # publishedDate is sometimes reset when a car is re-listed, so use the first publish.
        "listed_since": min(filter(None, published + [ad.get("publishedDate")]), default=None),
        "warranty_until": ad.get("warrantyUntil"),
        "location": (ad.get("partnerLocation") or {}).get("name"),
        # Company number of the retailer; several sites share one business.
        "dealer_group": (ad.get("partnerLocation") or {}).get("organizationNumber"),
        # Polestar UK itself selling directly, not a retailer.
        "polestar_direct": bool((ad.get("partnerLocation") or {}).get("isInternalPartner")),
        "handover": (ad.get("handoverLocation") or {}).get("name"),
        "delivered": ad.get("deliveryDate"),
        "history_tag": history_tag(note),
        "dealer_note": note,
        "miles": ad["mileageInfo"]["distance"],
        # Times an order was placed ("Sold") and the car came back on sale.
        "relisted": sum(1 for h in history if h["status"] == "Sold"),
        # Reserved cars drop off the site; a reservation that comes back to Published was released.
        "reservations_released": sum(1 for a, b in zip(statuses, statuses[1:]) if a == "InProgress" and b == "Published"),
        # Taken off sale (back to InStock) after being published, e.g. for prep or a price review.
        "withdrawn": sum(1 for a, b in zip(statuses, statuses[1:]) if a == "Published" and b == "InStock"),
        # "Wholesale" on one car so far: a long-listed service loan, possibly heading to trade.
        "order_flow": ad["statusInfo"].get("orderFlow"),
        # Set on a few older cars with no dealer note; meaning unclear (private-owner consignment?).
        "privately_traded": ad.get("isPrivatelyTraded"),
        # Only ever true when declared; false most likely means "not recorded", not "had an accident".
        "accident_free": vd.get("accidentFree") is True,
        "performance_optimized": bool(vd.get("performanceOptimized")),
        "vat_qualifying": ad.get("vatDeductible"),
        "arrival": ad.get("arrivalDateAtCompound"),
        "factory_complete": ad.get("factoryCompleteDate"),
        "ad_created": ad.get("created"),
        "edited": ad.get("versionTimestamp"),
    }


def load_market():
    try:
        return json.loads(MARKET_FILE.read_text())
    except FileNotFoundError:
        return {"started": None, "cars": {}}


def record():
    ads = fetch_all()
    if not ads:
        # An empty result is more likely an API hiccup than the market emptying.
        raise RuntimeError("no listings returned; not updating")
    market = load_market()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    market["started"] = market["started"] or now
    market["last_run"] = now
    cars = market["cars"]
    listed = set()
    for ad in ads:
        listed.add(ad["id"])
        price = ad["price"]["retail"]
        car = cars.setdefault(ad["id"], {"first_seen": now, "prices": []})
        if "gone_since" in car:
            # Back on sale: keep a record of the gap, it was likely a sale that fell through.
            car.setdefault("gaps", []).append([car.pop("gone_since"), now])
        car.pop("published", None)
        car.pop("fallen_through", None)
        car.update(car_details(ad))
        car["last_seen"] = now
        if not car["prices"] or car["prices"][-1][1] != price:
            car["prices"].append([now, price])
        # Polestar's "dealer" price, set on a few cars and sometimes above the asking price
        # (possibly the price before a cut). Kept as a history to check that over time.
        dealer = ad["price"].get("dealer")
        history = car.setdefault("dealer_prices", [])
        if (history[-1][1] if history else None) != dealer:
            history.append([now, dealer])
    for car_id, car in cars.items():
        if car_id not in listed and "gone_since" not in car:
            car["gone_since"] = now
    MARKET_FILE.write_text(json.dumps(market, separators=(",", ":"), sort_keys=True) + "\n")
    gone = sum("gone_since" in c for c in cars.values())
    print(f"{len(listed)} listed, {gone} gone, {len(cars)} tracked in total")


def report(out):
    market = load_market()
    if not market["cars"]:
        sys.exit("No market data yet; run `market.py record` first.")
    # Polestar's pre-owned finance offer, from the observer's daily check of the offers page.
    state = load_state() or {}
    data = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "started": market["started"],
        "last_run": market.get("last_run"),
        "detailUrl": DETAIL_URL,
        "finance": {
            "url": OFFERS_URL, "checked": state["offer_check"], "rates": state.get("offer_rates") or [],
            "lines": state.get("offer_lines") or [], "history": state.get("offer_history") or [],
        } if "offer_check" in state else None,
        "cars": [{"id": car_id, **car} for car_id, car in market["cars"].items()],
    }
    # Keep the JSON from closing the <script> tag it is embedded in.
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    Path(out).write_text(TEMPLATE.read_text().replace("__MARKET_DATA__", payload))
    print(f"wrote {out}")


def main():
    args = sys.argv[1:]
    if args[:1] == ["record"]:
        return record()
    if args[:1] == ["report"]:
        return report(args[1] if len(args) > 1 else HERE / "market.html")
    sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
