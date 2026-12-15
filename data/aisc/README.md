# AI Supply Chain Monitor — data

Static JSON behind https://mehrabiani.com/projects/aisc/.
The page is plain HTML and fetches these files directly from this repo over raw.githubusercontent.com, so there is no build step and no deploy.
A run is live about five minutes after its pull request merges into `main`.

## Files

| File | What it holds |
|---|---|
| `universe.json` | The companies tracked: ticker, name, short name, layer, exchange, one-line role. Changes rarely. |
| `snapshots/<date>.json` | One run of market values, keyed by ticker. `date` is the market close the figures reflect. Runs land on Monday (week open) and Friday (week close). |
| `briefs/<date>.json` | One run of written items, with sources. |
| `g20/<run_date>.json` | One run's G20 energy and critical-minerals items. `items: []` means checked, nothing new. No file means not checked. |
| `manifest.json` | Generated. Lists available dates, precomputes per-run totals for the trend chart and carries the newest 60 G20 items. |

Never hand-edit `manifest.json` — `scripts/aisc_update.py` rebuilds it from
whatever snapshots and briefs are on disk.

## Shapes

```jsonc
// snapshots/<date>.json
{
  "as_of": "2026-10-07",       // the market close these figures reflect
  "run_date": "2026-10-07",    // when the refresh ran
  "label": "Oct 7, 2026 close",
  "fx_note": "...", "source_note": "...",
  "values": {
    "NVDA": { "price": 237.47, "currency": "USD", "mcap_usd_b": 5730,
              "fwd_pe": 19.63, "as_of": "2026-10-07", "source": "https://…",
              "note": "optional caveat" }
  }
}

// briefs/<date>.json
{
  "date": "2026-10-07", "week_label": "Oct 1–7, 2026",
  "title": "…", "intro": "…", "movers_note": "…",
  "items": [{ "date": "2026-09-30", "headline": "…", "summary": "…",
              "layer": "memory", "companies": ["MU"],
              "source_url": "https://…", "source_name": "Micron press release" }]
}
```

`layer` must be one of: `hyperscaler`, `datacenter-cloud`, `servers`,
`networking-optics`, `compute`, `memory`, `foundry`, `packaging`, `substrates`,
`equipment`, `materials`, `eda-ip`, `energy`, `power-cooling`, `policy`.

```jsonc
// g20/<run_date>.json
{
  "schema": 1, "run_date": "2026-12-15", "retrieved_utc": "2026-12-15T22:30:00Z",
  "items": [{ "id": "2026-12-15-doral-declaration-energy", "date": "2026-12-15",
              "published": "2026-12-15", "headline": "…", "summary": "…",
              "topic": "energy", "source_type": "leaders-declaration", "parties": ["G20"],
              "source_name": "White House", "source_url": "https://…" }]
}

// manifest.json g20 block, always present
"g20": { "schema": 1, "checked": "2026-12-15", "files": 1, "items_total": 6,
         "truncated": 0, "items": [ /* newest first by date, then id */ ] }
```

G20 `topic` is `energy` or `critical-minerals`. `source_type` is one of `leaders-declaration`, `ministerial-outcome`, `government-release`, `joint-statement`, `news`.
`parties` holds `G20` or two-letter country codes. `date` and `published` are calendar dates where the issuer published. `retrieved_utc` is UTC.
`id` is the dedupe key. The same `id` in two files must match exactly. `checked: null` means no G20 file exists yet.
Every `source_url` must be https.

A company row keeps its own `as_of`. When it is more than three days older than
the snapshot's, the page flags that row as a stale quote rather than hiding it.
A missing value is `null`, never a carried-forward number.

## Publishing a run

```sh
git checkout -b aisc-<date> main
scripts/aisc_update.py --snapshot new-snapshot.json --brief new-brief.json --g20 new-g20.json
git add data/aisc && git commit -m "aisc: <date>" && git push origin aisc-<date>
```

Open a pull request into `main`.
The `aisc-guard` check must pass before it can merge: only `data/aisc/` may change, earlier snapshots and briefs stay untouched, and the script must exit 0.

The script refuses a snapshot whose tickers are not in `universe.json`, whose
dates are malformed, or where fewer than half the companies have a market cap,
so a failed data run cannot publish a half-empty run. Run it with no arguments
to rebuild the manifest alone (useful after deleting a bad run).

## Adding or removing a company

Edit `universe.json` only. The page derives every tier and layer total from it,
and `aisc_update.py` validates future snapshots against it. A ticker added here
shows an empty row until the next refresh prices it.
