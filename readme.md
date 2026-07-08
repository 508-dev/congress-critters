# CongressCritters

Dash app visualizing relationships between US congresspeople and corporations
as an interactive graph (stock trades, lobbying, campaign finance, district
industry ties), plus supporting tabs for company financials, district
economics, and committee membership.

## Run

```sh
python -m venv .venv          # if not already present
.venv/bin/pip install -r requirements.txt
.venv/bin/python preprocess.py   # builds cache/ from processed/ (~1 min, once)
.venv/bin/python app.py          # serves on http://127.0.0.1:8050
```

`app.py` auto-runs the preprocessing step if `cache/` is missing.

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
