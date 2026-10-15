# Polestar Observer

Polls Polestar UK's pre-owned stock for **MY2024–2027 Long range Single motor Polestar 2s with both the Plus and Pilot packs, at or under £30,000**
and pushes an iOS notification via [ntfy](https://ntfy.sh) when:

- a new matching car appears (high priority; tapping it opens the listing)
- a matching car's price drops, or a car over the cap drops under it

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
the delivery together. `state.json` is left alone. On GitHub: Actions → *Poll Polestar stock* →
**Run workflow** → tick *Only send a test notification*.

## Run it on GitHub Actions (free, nothing to host)

1. Push this folder to a GitHub repo (private is fine).
2. Settings → Secrets and variables → Actions → **Secrets** tab → add `NTFY_TOPIC`
   (a repository *variable* of the same name also works, but its value is shown in run logs).
3. Actions → *Poll Polestar stock* → **Run workflow** to test. It then runs every ~15 min and
   commits `state.json` back to the repo when it changes.

Note: GitHub disables scheduled workflows in public repos after 60 days with no repo activity.

## Or run it anywhere with cron (Pi, NAS, VPS)

```sh
*/15 * * * * NTFY_TOPIC=your-topic /usr/bin/python3 /path/to/polestar_observer.py >> /tmp/polestar.log 2>&1
```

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
