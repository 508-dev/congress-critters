# CongressCritters

Dash app visualizing relationships between US congresspeople and corporations
as an interactive graph (stock trades, lobbying, campaign finance, district
industry ties), plus supporting tabs for company financials, district
economics, and committee membership.

## Data

`processed/` is not in git — it's 1.3GB and most of it (raw lobbying events,
PyG graph exports, price-sequence tensors) isn't even read by this app. It's
hosted in a MinIO bucket on our Coolify instance instead. Ask a maintainer for
the `DATA_URL` (a public-read link to `processed-app.tar.gz`, the ~110MB
subset this app actually reads: the edge parquets `preprocess.py` aggregates,
`ml_dataset_continuous.csv`, and the three `*_features.parquet` files).

```sh
DATA_URL=https://<minio-host>/<bucket>/processed-app.tar.gz ./scripts/fetch_data.sh
```

A full backup tarball of everything that used to live in `processed/`
(including the unused ML artifacts) is archived in the same bucket as
`processed-full-backup.tar.gz`, in case another project needs it later.

To publish a new version of the data (maintainers only): regenerate the
tarball and run `scripts/upload_data.sh`, which needs `MINIO_ENDPOINT`,
`MINIO_BUCKET`, and MinIO access-key env vars set — see the script header.

### Standing up MinIO (maintainers only, one-time)

MinIO isn't in Coolify's one-click template list, but it's a plain Docker
image, so: in Coolify, **New Resource → Docker Compose (Empty)**, paste in
`deploy/minio-compose.yml`, and set `MINIO_ROOT_USER` /
`MINIO_ROOT_PASSWORD` as Coolify env vars for that resource before deploying
(see the file's header comment for the full walkthrough, including assigning
a domain to port 9000).

Once it's running, create a bucket (e.g. `congresscritters-data`) in the
MinIO console and set its anonymous access policy to **read-only** — download
this JSON as the bucket's custom policy (Console → bucket → Access Policy →
Custom), substituting the bucket name:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {"AWS": ["*"]},
      "Action": ["s3:GetObject"],
      "Resource": ["arn:aws:s3:::congresscritters-data/*"]
    }
  ]
}
```

That allows anonymous `GET` (so `DATA_URL` fetches work with no
credentials) but not listing, uploading, or deleting — uploads still require
the access key you create in Console → Access Keys, used by
`scripts/upload_data.sh`.

## Run

```sh
python -m venv .venv          # if not already present
.venv/bin/pip install -r requirements.txt
DATA_URL=... ./scripts/fetch_data.sh  # see "Data" above
.venv/bin/python preprocess.py   # builds cache/ from processed/ (~1 min, once)
.venv/bin/python app.py          # serves on http://127.0.0.1:8050
```

`app.py` auto-runs the preprocessing step if `cache/` is missing.

## Deploy

Docker build needs `DATA_URL` as a build arg (it fetches `processed/` itself,
same as local dev) — set it as a build-time environment variable in Coolify,
or pass it to compose:

```sh
DATA_URL=https://<minio-host>/<bucket>/processed-app.tar.gz docker compose build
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
