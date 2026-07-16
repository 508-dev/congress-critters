# CongressCritters

Dash app visualizing relationships between US congresspeople and corporations
as an interactive graph (stock trades, lobbying, campaign finance, district
industry ties), plus supporting tabs for company financials, district
economics, and committee membership.

## Data

`processed/` is not in git — it's 1.3GB and most of it (raw lobbying events,
PyG graph exports, price-sequence tensors) isn't even read by this app. It's
hosted in a Cloudflare R2 bucket instead (free at this scale: ~300MB total,
well under R2's 10GB/month free tier, and R2 has no egress fees). Ask a
maintainer for the `DATA_URL` (a public-read link to `processed-app.tar.gz`,
the ~110MB subset this app actually reads: the edge parquets
`preprocess.py` aggregates, `ml_dataset_continuous.csv`, and the three
`*_features.parquet` files).

Copy `.env.example` to `.env` and fill in `DATA_URL` — `scripts/fetch_data.sh`
auto-loads it:

```sh
cp .env.example .env   # fill in DATA_URL, then:
./scripts/fetch_data.sh
```

A full backup tarball of everything that used to live in `processed/`
(including the unused ML artifacts) is archived in the same bucket as
`processed-full-backup.tar.gz`, in case another project needs it later.

To publish a new version of the data (maintainers only): regenerate the
tarball and run `scripts/upload_data.sh`, which needs `R2_ENDPOINT`,
`R2_BUCKET`, and an R2 API token's access key/secret set in `.env` (or
exported) — see the script header.

### Setting up the R2 bucket (maintainers only, one-time)

1. Cloudflare dashboard → **R2 Object Storage** → Create bucket (e.g.
   `congresscritters-data`).
2. Bucket → **Settings** → **Public access** → enable the `r2.dev` public
   development URL. This is bucket-wide and read-only by nature (R2 doesn't
   support per-object ACLs, unlike S3/MinIO) — anonymous callers can `GET`
   objects by name but can't list the bucket or write to it. The resulting
   `https://pub-<hash>.r2.dev` URL is what `DATA_URL` and the Docker build
   arg point at.
3. R2 → **Manage API Tokens** → create a token scoped to this bucket (read +
   write). This gives you the `R2_ENDPOINT`
   (`https://<account-id>.r2.cloudflarestorage.com`) plus an access key and
   secret for `.env` — used only by `scripts/upload_data.sh`, never needed
   for downloads.

## Run

```sh
python -m venv .venv          # if not already present
.venv/bin/pip install -r requirements.txt
./scripts/fetch_data.sh         # see "Data" above (needs DATA_URL in .env)
.venv/bin/python preprocess.py   # builds cache/ from processed/ (~1 min, once)
.venv/bin/python app.py          # serves on http://127.0.0.1:8050
```

`app.py` auto-runs the preprocessing step if `cache/` is missing.

## Deploy

Docker build needs `DATA_URL` as a build arg (it fetches `processed/` itself,
same as local dev) — set it as a build-time environment variable in Coolify,
or pass it to compose:

```sh
DATA_URL=https://pub-<hash>.r2.dev/processed-app.tar.gz docker compose build
```

## How it works

- Raw event-level edge parquets (`processed/master_edges_parquet[_merged]/`)
  are aggregated to one row per (politician, company, relationship type) by
  `preprocess.py`; node metadata is extracted from `ml_dataset_continuous.csv`.
- All filtering happens server-side in Dash callbacks (`graph_data.py`); the
  browser only ever receives the currently rendered subgraph (capped at
  "Max edges"), never the full ~250MB dataset.
- The **Methodology** dropdown switches between the base and merged edge
  datasets; in merged mode, edge detail cards show cross-modality flags
  (e.g. a trading relationship that also has lobbying activity).
- Select a politician or company (or click a node → "Focus on this node")
  to see its ego network; otherwise the view shows the top-N relationships
  by within-type weight percentile.
- The **3D Graph** tab renders the same filtered subgraphs with
  [3d-force-graph](https://github.com/vasturiano/3d-force-graph) (vendored in
  `assets/`, no CDN needed). Dash callbacks fill a `dcc.Store`; the clientside
  bridge in `assets/graph3d.js` feeds it to the WebGL scene and pushes
  node/link clicks back to the server-side detail panel.
