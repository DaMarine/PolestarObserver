# Polestar model codes

The `modelCode` values that Polestar UK's pre-owned API (`searchVehicleAds`, market `gb`) accepts. Each search
covers one code, and there's no wildcard. An empty code returns only the two Polestar 1s. Found on
13 November 2026 by scanning codes 100–999. All cars counted were pre-owned.

| Code | Model (`displayName`) | Cars listed | Model years on sale |
|---|---|---|---|
| `232` | Polestar 1 | 2 | 2021 |
| `359` | Polestar 3 | 129 | 2024–2027 |
| `534` | Polestar 2 | 405 | 2021–2027 |
| `814` | Polestar 4 (207), Polestar 4 coupé (68) | 275 | 2025–2027 |
| `815` | Polestar 4 SUV | 1 | 2027 |
| `824` | Polestar 5 | 0 | – |

## Codes the website knows

The pre-owned site's own script (`/preowned-cars/static/index-<hash>.js`) maps each URL slug to a code. On
13 November 2026 that table was:

| Slug | Code |
|---|---|
| `polestar-1` | 232 |
| `polestar-2` | 534 |
| `polestar-3` | 359 |
| `polestar-4`, `polestar-4-coupe`, `polestar-4-coupé` | 814 |
| `polestar-4-suv` | 815 |
| `polestar-5` | 824 |

Polestar 5 (824) has no used cars yet, so the API scan can't find it. The API returns the same empty list for a
real code with no cars, an unused code and even `"zzz"`. The website's table is the only place found so far that
lists a model before any cars are on sale.

## Notes

- `534` is the code the observer and market recorder search (`MODEL_CODE` in `polestar_observer.py`).
- The Polestar 4 shows how a variant can get its own code. The version with a rear window, "Polestar 4 SUV",
  has its own code (815). The original car stays on 814, where some ads are named "Polestar 4 coupé" and others "Polestar 4".
- The next-generation Polestar 2 (MY2028) may get a new code in the same way. From 1 January 2027 the observer
  reads the website's table (above) once a day, on the first run from 16:55 UK time. A new `polestar-2…` code is alerted, saved
  to `state.json` (`model_codes`) and searched from then on. The last table read is in `state.json` under `site_models`.
- The first table above came from a one-off scan of codes 100–999 on 13 November 2026. That scan has been dropped in favour of
  the website's table.
