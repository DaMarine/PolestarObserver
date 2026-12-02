# Polestar Observer

Polls Polestar UK's pre-owned stock for **MY2024–2027 Long range Single motor Polestar 2s with both the Plus and Pilot packs, at or under £30,000**
and pushes an iOS notification via [ntfy](https://ntfy.sh) when:

- a new matching car appears (high priority; tapping it opens the listing)
- a matching car's price drops, or a car over the cap drops under it
- a car that was removed comes back on sale (removed cars are remembered for 30 days)
- a matching car under the cap is sold, i.e. disappears from the listings (it may also just have been reserved or withdrawn)

Separately, it watches for the **next-generation Polestar 2 (MY2028 on)** in any motor, spec or price, marked ✨:
the first sighting and each new one (urgent priority), then price drops, returns and departures. A batch of more
than three at once comes as one summary.

The new car is on a new platform and may get its own model code in Polestar's API, as the Polestar 4 SUV did.
The pre-owned site's own script maps each model's URL slug to its code, and lists a model before any car of it is
on sale. The API can't tell a code with no cars from one that doesn't exist. From 1 January 2027 the observer reads that
table once a day, on the first run from 16:55 UK time (GMT or BST). A new `polestar-2…` code is alerted (urgent) and from then on
both the alerts and the market recorder search it. Any other change to the table is alerted too, and so is the
table going missing, e.g. after a site redesign. See [MODEL_CODES.md](MODEL_CODES.md).

It also reads Polestar's [pre-owned offers page](https://www.polestar.com/uk/offers/pre-owned/) once a day, on the
first run from 16:55 UK time (this one runs already, not just from 2027), and sends a high-priority 💷 alert whenever
the finance APR changes, on that page or on any offer page it links to (today the PCP offer and the charger offer).
That includes the APR disappearing or the page going away, which is reported as "none listed". It also alerts when a
pre-owned offer page is added or retitled (high priority; an event might come as its own page, or without a rate cut)
or ends (normal priority), all in one alert a day. Discounted rates have come in short events (5.9% for orders between
11 and 21 June 2026, against 10.9% now), so they're easy to miss. The first check only records what's there. An offer
extended at the same rate and title doesn't alert.

The first run sends one summary of everything currently matching and records it in `state.json`.
Changing the search settings (below) also sends a fresh summary instead of an alert per car.

It calls the same GraphQL API the [search page](https://www.polestar.com/uk/preowned-cars/search-result/polestar-2/)
uses, so no browser/scraping is needed. Python 3 stdlib only.

## Phone setup

1. Install **ntfy** from the App Store.
2. Pick a long random topic name (anyone who knows it can read/post to it), e.g. `uuidgen`.
3. In the app: **+** → subscribe to that topic on `ntfy.sh`.

## Test notification

```sh
NTFY_TOPIC=your-topic python3 polestar_observer.py --test
```

This sends a `[TEST]` alert for the cheapest car that currently matches, so it checks the API and
the delivery together. `--test-new-gen` sends what a MY2028 alert looks like, using the cheapest car of the newest
model year in `MODEL_YEARS`. `--test-offer` sends what a 💷 APR change alert looks like, from the live offer pages, as if
June 2026's 5.9% had just ended. None of them touches `state.json`.

## Running on a server with cron

```cron
NTFY_TOPIC=your-topic
*/10 * * * * cd ~/PolestarObserver && flock -n /tmp/polestar.lock python3 polestar_observer.py >> ~/polestar.log 2>&1
```

`state.json` is local to the server and not tracked in git, so `git pull` is safe.

## Status

```sh
python3 polestar_observer.py --status
```

Prints, from saved state (no API call), the matching cars under the cap with how long each has been
listed, cars removed in the last 30 days, every MY2028+ car seen, the model codes being searched, and the pre-owned
finance APR and offer pages last seen.

## GitHub Actions

The workflow is manual-only and just sends a test notification: Actions → *Send test notification* →
**Run workflow**. Needs `NTFY_TOPIC` under Settings → Secrets and variables → Actions → **Secrets**.

## Market history and value report

`market.py` records the whole used Polestar 2 market (every year, motor and spec, not just the cars the
alerts look for), so you can see depreciation, what packs are worth, and how fast each spec sells.

```cron
15 * * * * cd ~/PolestarObserver && python3 market.py record >> ~/polestar-market.log 2>&1
```

`market.json` keeps every car ever seen, with its price changes and when it appeared and left the site,
so time-to-sell and price cuts build up over time. To see it:

```sh
python3 market.py report            # writes market.html; open it in a browser
```

The page fits a price model (age, mileage, motor, packs) to the cars currently listed and those that left
the site in the last 60 days, plots asking price and the depreciation you'd pay over a chosen ownership
period, and ranks the listed cars by it.
It also tracks the lowest price seen for each model year with Plus and Pilot, and has a finance
calculator that works out Polestar Finance's PCP and HP payments the way the website does, without the
website's cap on the deposit. Under the title it shows Polestar's current pre-owned finance offer (APR, order deadline,
the previous rate once it has changed, and when it was checked), read from the observer's daily check in `state.json`.
The calculator starts at that APR until you type your own. `MARKET_FILE` overrides where the history is kept.

## Configuration (env vars)

| Var | Default | |
|---|---|---|
| `NTFY_TOPIC` | – | Required for notifications (otherwise it just prints) |
| `NTFY_URL` | `https://ntfy.sh` | Self-hosted ntfy server |
| `MODEL_YEARS` | `2024,2025,2026,2027` | Comma-separated |
| `MAX_PRICE` | `30000` | £, inclusive |
| `MOTOR` | `Long range Single motor` | As labelled on the site; empty = any |
| `ALLOW_PILOT_LITE` | off | Also accept the cut-down "Pilot lite" pack |
| `STATE_FILE` | `./state.json` | |
| `GONE_RETENTION_DAYS` | `30` | How long removed cars are remembered |
| `NEW_GEN_FROM` | `2028` | First model year alerted in any spec |
| `MODEL_CODES` | – | Extra Polestar 2 model codes to search, comma-separated (the daily table check normally finds them) |
