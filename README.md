# hs-legislation

Fetched copies of health and safety legislation from official sources. Not an official source itself.

Every file here is a copy of public NZ legislation from the [NZ Legislation API](https://api.legislation.govt.nz). It is not the official version: check [legislation.govt.nz](https://www.legislation.govt.nz).

## What's here

A weekly workflow fetches the latest version of each instrument listed in `regions/nz/instruments.json`, plus a title search for "health and safety". When an instrument has a new version, it downloads that version's XML, converts it to Markdown, and commits the result to `data/nz/`.

| File | Holds |
|---|---|
| `data/nz/index.json` | When the data was generated, each instrument's latest version, which sections changed in that version, the search results, and any errors |
| `data/nz/works/<work_id>/contents.json` | The version, and every section with its heading, part and file name |
| `data/nz/works/<work_id>/full.md` | The whole instrument |
| `data/nz/works/<work_id>/s<label>.md` | One section (`schedule-<n>.md` for a schedule) |

Read them from raw links, for example:

```
https://raw.githubusercontent.com/hazardjoe/hs-legislation/main/data/nz/index.json
https://raw.githubusercontent.com/hazardjoe/hs-legislation/main/data/nz/works/act_public_2015_70/s36.md
```

### index.json

- `generated_at`: when the workflow last ran (UTC). Every run commits a change here, even when nothing else changed.
- `instruments[].latest`: the latest version's ID, as-at date, status and official links.
- `instruments[].changes`: for the latest version, the section labels that changed, were added or were removed since the previous version this repo held. `null` when the repo has held only one version.
- `errors`: works (or `search`) that couldn't be fetched this run. Their files and entries are kept from the last good run.

## Schedule

Sundays at 06:30 UTC, and by hand from the Actions tab ("Fetch legislation"). The XML is downloaded only when a work's latest version is new.

GitHub turns off scheduled workflows in a public repo after 60 days with no activity. Every run commits a change to `index.json` to keep the repo active, but GitHub's docs don't say whether a workflow's own commits count, so check the Actions tab every few weeks. If the schedule has been turned off, turn it back on there.

## Regions

Code and data are organised by region. Only `nz` is built. Another region would need its own `regions/<code>/instruments.json`, a module under `legislation/<code>/`, and a branch in `legislation/build.py`.

## Adding an NZ instrument

1. Find its work ID: the legislation.govt.nz path with `_` for `/`, for example `act/public/2015/70` is `act_public_2015_70`.
2. Add it to `regions/nz/instruments.json`.
3. Run the workflow from the Actions tab.

## API key

The NZ Legislation API needs a key. It is held as the repository secret `NZ_LEGISLATION_API_KEY` and sent only in the `X-Api-Key` header to `api.legislation.govt.nz` and `www.legislation.govt.nz`.

## Running locally

Python 3.9 or later, standard library only.

```sh
python3 -m unittest
NZ_LEGISLATION_API_KEY=... python3 -m legislation.build nz
```
