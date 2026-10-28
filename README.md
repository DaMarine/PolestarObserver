# Polestar Observer

Polls Polestar UK's pre-owned stock for **MY2024–2027 Long range Single motor Polestar 2s with both the Plus and Pilot packs, at or under £30,000**
and pushes an iOS notification via [ntfy](https://ntfy.sh) when:

- a new matching car appears (high priority; tapping it opens the listing)
- a matching car's price drops, or a car over the cap drops under it
- a car that was removed comes back on sale (removed cars are remembered for 30 days)
- a matching car under the cap is sold, i.e. disappears from the listings (it may also just have been reserved or withdrawn)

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
the delivery together. `state.json` is left alone.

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
listed, and cars removed in the last 30 days.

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
website's cap on the deposit. `MARKET_FILE` overrides where the history is kept.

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
