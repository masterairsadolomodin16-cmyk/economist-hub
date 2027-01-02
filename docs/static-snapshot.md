# The static snapshot

The Economist Hub is a live application: it reads its store on every request,
refreshes itself through the day and posts to Discord.  A **snapshot** is the
same terminal frozen at one hour and served by nothing but a folder of files.

It exists so that the terminal can be **opened from anywhere** - a link on
another machine, a phone, a browser that has never seen the hub before - and
still show the real readings rather than a mock-up.

## What a snapshot is, and what it is not

| | The live terminal | The snapshot |
|---|---|---|
| Where it runs | on the machine that holds the store | anywhere - any static host |
| How fresh | it reads the store on every request | it holds one hour's readings |
| What it says about itself | `LIVE · live` | `LIVE · snapshot`, with a notice along the foot of the frame |
| Where the numbers come from | the store, now | the store, when the snapshot was baked |

The rule the snapshot lives under is the same one the rest of the hub lives
under: **nothing is ever presented as current unless it is current.**  A
snapshot that looked like a live terminal would be a lie the reader cannot
see, so the moment the page discovers it is reading a snapshot it

* says so in a notice along the foot of the frame, naming the hour;
* turns the `LIVE` indicator from `live` to `snapshot`;
* and the freshness line keeps reporting the age of each source, because a
  snapshot is exactly as old as its freshest source and no fresher.

## How it is baked

```powershell
& 'D:\Economists Hub\.venv\Scripts\python.exe' scripts\export_static.py
```

The exporter writes a self-contained tree:

```
site/
├── index.html              the front end
├── assets/css, assets/js   the stylesheet and the ES modules
├── static/                 the instrument, the icons and the vendored libraries
├── vendor/plotly.min.js    the Plotly bundle
├── api/                    the baked payloads, one file per route
└── export.json             the manifest
```

The payloads are assembled by `server/api.py` - **the same modules the live
server calls** - so the snapshot and the terminal cannot tell different stories
about the same store.  The exporter computes no reading of its own.

Every route the front end can ask for is baked: the summary, the dimensions,
the calendar, the data-health record, the continuity record, the annual panel,
the reference library, the history for all six horizons, every research chart
for every key and every horizon, and the printable decision terminal as a PDF.
A chart that cannot be built from the store is left out and recorded in the
manifest under `failed` - one broken figure never costs the reader the
terminal.

## How the front end finds it

The manifest is the whole contract.  It maps **the route the front end asked
for** to the file that holds it:

```json
{
  "exported_at": "2027-01-02T04:30:19Z",
  "note": "A snapshot, not a live terminal. ...",
  "routes": ["/api/summary", "/api/history?horizon=3Y", "..."],
  "files": { "/api/summary": "api/api__summary.json", "...": "..." },
  "counts": { "payloads": 75, "assets": 13, "pdf": true, "failed": 0 }
}
```

`web/js/api.js` reads the manifest once.  When a live request fails - the
server is not there, the page was opened from a static host - it looks the
route up in the manifest and reads the baked file instead.  The two sides
never have to agree on a naming rule, because the manifest is what connects
them.

The same tree has to work at the root of a host **and** inside a directory of
its own, so every address in the front end is relative: the root is read from
where the module actually lives (`new URL("../../", import.meta.url)`) rather
than written down.

## The tests

`tests/test_static_export.py` is the guard:

* every route `web/js/app.js` can ask for is baked, and every file the
  manifest names exists and is not empty;
* the baked summary and the baked chart are byte-for-byte the payloads the
  live API serves from the same store;
* the snapshot carries the whole terminal - the front end, the instrument, the
  vendored libraries and the assessment;
* and the front end **cannot** present a snapshot as live: the manifest
  fallback exists, the notice exists, and the live indicator is told about it.

## Refreshing the snapshot

The snapshot is a build artefact.  Re-run the exporter whenever the store has
moved on, and publish the tree again:

```powershell
& 'D:\Economists Hub\.venv\Scripts\python.exe' scripts\export_static.py
```

The `site/` folder is git-ignored: it is regenerated from the store, not
versioned.
