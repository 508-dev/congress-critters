import dash_cytoscape as cyto
import pandas as pd
from dash import (Dash, html, dcc, callback, clientside_callback,
                  ClientsideFunction, ctx, Output, Input, State, no_update)
import plotly.express as px

import graph_data as gd

# --- Load data ---
companies = pd.read_parquet("processed/company_features.parquet")
districts = pd.read_parquet("processed/district_economics_cbp.parquet")
politicians = pd.read_parquet("processed/politician_features.parquet")

FINANCIAL_METRICS = [
    "Revenues", "NetIncomeLoss", "GrossProfit", "OperatingIncomeLoss",
    "Assets", "Liabilities", "StockholdersEquity",
    "CashAndCashEquivalentsAtCarryingValue",
    "EarningsPerShareBasic", "ResearchAndDevelopmentExpense",
]

NAICS_LABELS = {
    "NAICS_EMP_0":  "Total",
    "NAICS_EMP_11": "Agriculture",
    "NAICS_EMP_21": "Mining",
    "NAICS_EMP_22": "Utilities",
    "NAICS_EMP_23": "Construction",
    "NAICS_EMP_31": "Manufacturing (31)",
    "NAICS_EMP_32": "Manufacturing (32)",
    "NAICS_EMP_33": "Manufacturing (33)",
    "NAICS_EMP_42": "Wholesale Trade",
    "NAICS_EMP_44": "Retail (44)",
    "NAICS_EMP_45": "Retail (45)",
    "NAICS_EMP_48": "Transportation (48)",
    "NAICS_EMP_49": "Transportation (49)",
    "NAICS_EMP_51": "Information",
    "NAICS_EMP_52": "Finance & Insurance",
    "NAICS_EMP_53": "Real Estate",
    "NAICS_EMP_54": "Professional Services",
    "NAICS_EMP_55": "Management",
    "NAICS_EMP_56": "Admin & Waste",
    "NAICS_EMP_61": "Education",
    "NAICS_EMP_62": "Health Care",
    "NAICS_EMP_71": "Arts & Entertainment",
    "NAICS_EMP_72": "Accommodation & Food",
    "NAICS_EMP_81": "Other Services",
    "NAICS_EMP_99": "Unclassified",
}

COMMITTEE_COLS = [c for c in politicians.columns if c.startswith("Com_") and c != "Com_"]

app = Dash(__name__, title="CongressCritters", suppress_callback_exceptions=True)
server = app.server

# ── Layout ───────────────────────────────────────────────────────────────────
app.layout = html.Div([
    html.H1("CongressCritters", style={"textAlign": "center", "marginBottom": "8px"}),
    dcc.Tabs(id="tabs", value="graph", children=[
        dcc.Tab(label="Relationship Graph", value="graph"),
        dcc.Tab(label="3D Graph", value="graph3d"),
        dcc.Tab(label="Company Financials", value="companies"),
        dcc.Tab(label="District Economics", value="districts"),
        dcc.Tab(label="Politician Committees", value="politicians"),
    ]),
    html.Div(id="tab-content", style={"padding": "16px"}),
])

# ── Relationship graph tab ────────────────────────────────────────────────────
GRAPH_STYLESHEET = [
    {"selector": "node", "style": {
        "label": "data(label)",
        "font-size": "9px",
        # hides labels while zoomed out so the overview isn't text soup;
        # zoom in and they appear
        "min-zoomed-font-size": 8,
        "background-color": "data(color)",
        "width": 18, "height": 18,
    }},
    {"selector": 'node[kind = "company"]', "style": {
        "shape": "round-rectangle",
        "width": 22, "height": 14,
    }},
    {"selector": "edge", "style": {
        "line-color": "data(color)",
        "width": "data(width)",
        "opacity": 0.55,
        "curve-style": "haystack",
    }},
    {"selector": ":selected", "style": {
        "border-width": 3, "border-color": "#111",
        "line-color": "#111", "opacity": 1,
    }},
]

DETAIL_STYLE = {
    "width": "300px", "flexShrink": 0, "padding": "12px",
    "border": "1px solid #ddd", "fontSize": "13px", "overflowY": "auto",
    "maxHeight": "70vh",
}

def _control(label, component, width="170px"):
    return html.Div([html.Label(label, style={"fontSize": "12px", "fontWeight": "bold"}), component],
                    style={"width": width})

def graph_controls(p):
    """Filter controls shared by the 2D and 3D graph tabs; ids are prefixed
    so each tab's callbacks stay independent."""
    return [
        html.Div([
            _control("Methodology", dcc.Dropdown(
                [{"label": "Base", "value": "base"}, {"label": "Merged (cross-modality)", "value": "merged"}],
                value="base", clearable=False, id=f"{p}-methodology-dd"), "190px"),
            _control("Relationship types", dcc.Checklist(
                [{"label": f" {lbl}", "value": et} for et, lbl in gd.ETYPE_LABELS.items()],
                value=["trade", "campaign_finance"], id=f"{p}-etypes-cl",
                style={"fontSize": "12px"}), "180px"),
            _control("State", dcc.Dropdown(gd.STATE_OPTIONS, multi=True, id=f"{p}-state-dd")),
            _control("Party", dcc.Dropdown(["Democrat", "Republican", "Independent"], multi=True, id=f"{p}-party-dd")),
            _control("Chamber", dcc.Dropdown(["Both", "House", "Senate"], value="Both", clearable=False, id=f"{p}-chamber-dd"), "110px"),
            _control("Company sector", dcc.Dropdown(gd.SECTOR_OPTIONS, multi=True, id=f"{p}-sector-dd")),
            _control("Focus politician", dcc.Dropdown(gd.POLITICIAN_OPTIONS, id=f"{p}-politician-dd", placeholder="All")),
            _control("Focus company", dcc.Dropdown(gd.COMPANY_OPTIONS, id=f"{p}-company-dd", placeholder="All"), "220px"),
            _control("Min events", dcc.Input(type="number", value=1, min=1, id=f"{p}-minev-in",
                                             style={"width": "70px"}), "80px"),
            _control("Max edges", dcc.Input(type="number", value=300, min=10, max=1500, step=10, id=f"{p}-maxedges-in",
                                            style={"width": "80px"}), "90px"),
        ], style={"display": "flex", "gap": "12px", "flexWrap": "wrap", "alignItems": "flex-start"}),
        html.Div([
            html.Label("Years", style={"fontSize": "12px", "fontWeight": "bold"}),
            dcc.RangeSlider(gd.YEAR_MIN, gd.YEAR_MAX, 1, value=[gd.YEAR_MIN, gd.YEAR_MAX],
                            marks={y: str(y) for y in range(gd.YEAR_MIN, gd.YEAR_MAX + 1, 5)},
                            tooltip={"placement": "bottom"}, id=f"{p}-years-sl"),
        ], style={"marginTop": "8px"}),
        html.Div(id=f"{p}-stats", style={"fontSize": "13px", "color": "#555", "margin": "8px 0"}),
    ]

def graph_legend():
    return html.Div([
        html.Span("Edges: ", style={"fontWeight": "bold"}),
        *[html.Span([html.Span("■ ", style={"color": c}), f"{gd.ETYPE_LABELS[et]}  "])
          for et, c in gd.ETYPE_COLORS.items()],
        html.Span("   Nodes: ", style={"fontWeight": "bold"}),
        html.Span([html.Span("● ", style={"color": "#1f77b4"}), "Democrat  "]),
        html.Span([html.Span("● ", style={"color": "#d62728"}), "Republican  "]),
        html.Span("▬ companies colored by sector"),
    ], style={"fontSize": "12px", "color": "#444", "marginTop": "6px"})

def render_graph_tab():
    return html.Div([
        *graph_controls("g"),
        html.Div([
            cyto.Cytoscape(
                id="g-cyto",
                layout={"name": "cose", "animate": False, "nodeRepulsion": 8000},
                stylesheet=GRAPH_STYLESHEET,
                style={"width": "100%", "height": "70vh", "border": "1px solid #ddd"},
            ),
            html.Div(id="g-detail", style=DETAIL_STYLE),
        ], style={"display": "flex", "gap": "12px"}),
        graph_legend(),
    ])

def render_graph3d_tab():
    return html.Div([
        *graph_controls("g3"),
        html.Div([
            html.Div(id="g3-container",
                     style={"width": "100%", "height": "70vh", "border": "1px solid #ddd",
                            "overflow": "hidden", "backgroundColor": "#0b0e1a"}),
            html.Div(id="g3-detail", style=DETAIL_STYLE),
        ], style={"display": "flex", "gap": "12px"}),
        html.Div([
            graph_legend(),
            html.Span("  ·  Drag to orbit, scroll to zoom, click nodes/edges for details.",
                      style={"fontSize": "12px", "color": "#444"}),
        ]),
        dcc.Store(id="g3-data"),
        dcc.Store(id="g3-tapped"),
        html.Div(id="g3-mounted", style={"display": "none"}),
    ])

# ── Tab router ───────────────────────────────────────────────────────────────
@callback(Output("tab-content", "children"), Input("tabs", "value"))
def render_tab(tab):
    if tab == "graph":
        return render_graph_tab()

    if tab == "graph3d":
        return render_graph3d_tab()

    if tab == "companies":
        return html.Div([
            html.Div([
                html.Label("Ticker"),
                dcc.Dropdown(
                    sorted(companies["Ticker"].unique()),
                    value="AAPL",
                    id="ticker-dd",
                    style={"width": "200px"},
                ),
                html.Label("Metric", style={"marginLeft": "16px"}),
                dcc.Dropdown(
                    FINANCIAL_METRICS,
                    value="Revenues",
                    id="metric-dd",
                    style={"width": "280px"},
                ),
            ], style={"display": "flex", "alignItems": "center", "gap": "8px", "flexWrap": "wrap"}),
            dcc.Graph(id="company-graph"),
        ])

    if tab == "districts":
        states = sorted(districts["State"].unique())
        return html.Div([
            html.Div([
                html.Label("State"),
                dcc.Dropdown(states, value=states[0], id="dist-state-dd", style={"width": "120px"}),
                html.Label("District", style={"marginLeft": "16px"}),
                dcc.Dropdown(id="dist-district-dd", style={"width": "120px"}),
                html.Label("Year", style={"marginLeft": "16px"}),
                dcc.Dropdown(id="dist-year-dd", style={"width": "140px"}),
            ], style={"display": "flex", "alignItems": "center", "gap": "8px", "flexWrap": "wrap"}),
            dcc.Graph(id="district-graph"),
        ])

    if tab == "politicians":
        congresses = sorted(politicians["Meeting"].unique())
        return html.Div([
            html.Div([
                html.Label("Congress"),
                dcc.Dropdown(congresses, value=congresses[-1], id="pol-congress-dd", style={"width": "120px"}),
                html.Label("Chamber", style={"marginLeft": "16px"}),
                dcc.Dropdown(["H", "S", "Both"], value="H", id="pol-chamber-dd", style={"width": "120px"}),
            ], style={"display": "flex", "alignItems": "center", "gap": "8px", "flexWrap": "wrap"}),
            dcc.Graph(id="politician-graph"),
        ])

# ── Graph callbacks (2D and 3D) ───────────────────────────────────────────────
def _subgraph_kwargs(methodology, etypes, states, parties, chamber, sectors,
                     politician, company, years, min_events, max_edges):
    return dict(
        methodology=methodology or "base",
        edge_types=etypes,
        states=states,
        parties=parties,
        chamber=chamber,
        sectors=sectors,
        politician=politician,
        company=company,
        year_range=years,
        min_events=min_events or 1,
        max_edges=max_edges or 300,
    )

def _graph_inputs(p):
    return [
        Input(f"{p}-methodology-dd", "value"),
        Input(f"{p}-etypes-cl", "value"),
        Input(f"{p}-state-dd", "value"),
        Input(f"{p}-party-dd", "value"),
        Input(f"{p}-chamber-dd", "value"),
        Input(f"{p}-sector-dd", "value"),
        Input(f"{p}-politician-dd", "value"),
        Input(f"{p}-company-dd", "value"),
        Input(f"{p}-years-sl", "value"),
        Input(f"{p}-minev-in", "value"),
        Input(f"{p}-maxedges-in", "value"),
    ]

def _edge_card(edge):
    rows = [
        html.H4(edge["etype_label"]),
        html.P(edge["weight_desc"]),
        html.P(f"Events: {edge['event_count']}"),
        html.P(f"Active: {edge['first']} → {edge['last']}"),
    ]
    if edge.get("cross_modality"):
        rows.append(html.P(f"Also connected via: {edge['cross_modality']}",
                           style={"fontStyle": "italic"}))
    return rows

def _node_card(node, focus_btn_id):
    if node["kind"] == "politician":
        rows = [
            html.H4(node["label"]),
            html.P(f"{node['party']} — {node['state']} ({node['chamber']})"),
        ]
        if node["committees"]:
            rows.append(html.P(f"Committees: {node['committees']}"))
    else:
        rows = [
            html.H4(node["company"]),
            html.P(f"Ticker: {node['ticker']}"),
            html.P(f"Sector: {node['sector']}"),
            html.P(f"Industry: {node['industry']}"),
        ]
    rows.append(html.Button("Focus on this node", id=focus_btn_id, n_clicks=0,
                            style={"marginTop": "8px"}))
    return rows

_DETAIL_PLACEHOLDER = html.P("Click a node or edge for details.", style={"color": "#888"})


@callback(Output("g-cyto", "elements"), Output("g-stats", "children"), _graph_inputs("g"))
def update_graph(methodology, etypes, *rest):
    if not etypes:
        return [], "Select at least one relationship type"
    return gd.get_subgraph(**_subgraph_kwargs(methodology, etypes, *rest))


@callback(
    Output("g-detail", "children"),
    Input("g-cyto", "tapNodeData"),
    Input("g-cyto", "tapEdgeData"),
)
def update_detail(node, edge):
    prop = (ctx.triggered[0]["prop_id"] if ctx.triggered else "")
    if prop.endswith("tapEdgeData") and edge:
        return _edge_card(edge)
    if node:
        return _node_card(node, "g-focus-btn")
    return _DETAIL_PLACEHOLDER


@callback(
    Output("g-politician-dd", "value"),
    Output("g-company-dd", "value"),
    Input("g-focus-btn", "n_clicks"),
    State("g-cyto", "tapNodeData"),
    prevent_initial_call=True,
)
def focus_node(n_clicks, node):
    if not n_clicks or not node:
        return no_update, no_update
    if node["kind"] == "politician":
        return node["bioguide"], None
    return None, node["ticker"]


@callback(Output("g3-data", "data"), Output("g3-stats", "children"), _graph_inputs("g3"))
def update_graph3d(methodology, etypes, *rest):
    if not etypes:
        return {"nodes": [], "links": []}, "Select at least one relationship type"
    return gd.get_subgraph_3d(**_subgraph_kwargs(methodology, etypes, *rest))


# Feeds the Store into the ForceGraph3D instance (assets/graph3d.js).
clientside_callback(
    ClientsideFunction(namespace="graph3d", function_name="update"),
    Output("g3-mounted", "children"),
    Input("g3-data", "data"),
)


@callback(Output("g3-detail", "children"), Input("g3-tapped", "data"))
def update_detail3d(tapped):
    if not tapped:
        return _DETAIL_PLACEHOLDER
    if tapped["type"] == "edge":
        return _edge_card(tapped["data"])
    return _node_card(tapped["data"], "g3-focus-btn")


@callback(
    Output("g3-politician-dd", "value"),
    Output("g3-company-dd", "value"),
    Input("g3-focus-btn", "n_clicks"),
    State("g3-tapped", "data"),
    prevent_initial_call=True,
)
def focus_node3d(n_clicks, tapped):
    if not n_clicks or not tapped or tapped["type"] != "node":
        return no_update, no_update
    node = tapped["data"]
    if node["kind"] == "politician":
        return node["bioguide"], None
    return None, node["ticker"]


# ── Company callbacks ─────────────────────────────────────────────────────────
@callback(
    Output("company-graph", "figure"),
    Input("ticker-dd", "value"),
    Input("metric-dd", "value"),
)
def update_company(ticker, metric):
    df = companies[companies["Ticker"] == ticker].sort_values("FiledDate")
    fig = px.line(df, x="FiledDate", y=metric, title=f"{ticker} — {metric} (log-scaled)")
    fig.update_layout(xaxis_title="Filed Date", yaxis_title=f"{metric} (log)")
    return fig

# ── District callbacks ────────────────────────────────────────────────────────
@callback(Output("dist-district-dd", "options"), Output("dist-district-dd", "value"), Input("dist-state-dd", "value"))
def update_districts(state):
    opts = sorted(districts[districts["State"] == state]["District"].unique())
    return opts, (opts[0] if opts else None)

@callback(Output("dist-year-dd", "options"), Output("dist-year-dd", "value"),
          Input("dist-state-dd", "value"), Input("dist-district-dd", "value"))
def update_years(state, district):
    if not district:
        return [], None
    sub = districts[(districts["State"] == state) & (districts["District"] == district)]
    years = sorted(sub["ReleaseDate"].dt.year.unique())
    opts = [{"label": str(y), "value": y} for y in years]
    return opts, (years[-1] if years else None)

@callback(
    Output("district-graph", "figure"),
    Input("dist-state-dd", "value"),
    Input("dist-district-dd", "value"),
    Input("dist-year-dd", "value"),
)
def update_district(state, district, year):
    if not district or not year:
        return px.bar(title="Select a district and year")
    sub = districts[
        (districts["State"] == state) &
        (districts["District"] == district) &
        (districts["ReleaseDate"].dt.year == year)
    ]
    if sub.empty:
        return px.bar(title="No data")
    row = sub.sort_values("ReleaseDate").iloc[-1]
    naics_cols = [c for c in NAICS_LABELS if c in row.index and c != "NAICS_EMP_0"]
    values = [row[c] for c in naics_cols]
    labels = [NAICS_LABELS[c] for c in naics_cols]
    df_plot = pd.DataFrame({"Sector": labels, "Employment": values}).sort_values("Employment", ascending=True)
    fig = px.bar(df_plot, x="Employment", y="Sector", orientation="h",
                 title=f"{state}-{district} Employment by Sector ({year})")
    return fig

# ── Politician callbacks ──────────────────────────────────────────────────────
@callback(
    Output("politician-graph", "figure"),
    Input("pol-congress-dd", "value"),
    Input("pol-chamber-dd", "value"),
)
def update_politicians(congress, chamber):
    df = politicians[politicians["Meeting"] == congress]
    if chamber != "Both":
        df = df[df["Chamber"] == chamber]
    if df.empty:
        return px.bar(title="No data")
    totals = df[COMMITTEE_COLS].sum().reset_index()
    totals.columns = ["Committee", "Members"]
    totals["Committee"] = totals["Committee"].str.replace("Com_", "", regex=False)
    totals = totals.sort_values("Members", ascending=True)
    fig = px.bar(totals, x="Members", y="Committee", orientation="h",
                 title=f"Congress {congress} — Committee Membership Count ({'House' if chamber == 'H' else 'Senate' if chamber == 'S' else 'Both'})")
    return fig

if __name__ == "__main__":
    app.run(debug=True)
