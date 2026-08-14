import dash_bootstrap_components as dbc
import dash_cytoscape as cyto
from dash import (Dash, html, dcc, callback, clientside_callback,
                  ClientsideFunction, ctx, Output, Input, State, no_update)
import plotly.express as px

import graph_data as gd

app = Dash(
    __name__,
    title="CongressCritters",
    suppress_callback_exceptions=True,
    external_stylesheets=[dbc.themes.FLATLY],
)
server = app.server

# Consistent categorical colors, reused across every chart on every tab so
# "Democrat" or "Technology" always reads as the same color no matter which
# view you're looking at.
PARTY_COLORS = gd.PARTY_COLORS
SECTOR_COLORS = gd.SECTOR_COLORS
NEUTRAL_BAR = "#2c6fbb"  # single-hue sequential default for one-series bars

# ── Small shared building blocks ──────────────────────────────────────────────
def _control(label, component, width=None):
    col_kwargs = {"lg": width} if width else {}
    return dbc.Col([
        html.Label(label, className="small fw-bold text-muted mb-1"),
        component,
    ], xs=12, md=6, className="mb-2", **col_kwargs)


def stat_tile(value, label, color="#2c3e50"):
    return dbc.Card(
        dbc.CardBody([
            html.Div(value, className="fs-3 fw-bold", style={"color": color}),
            html.Div(label, className="small text-muted text-uppercase"),
        ]),
        className="shadow-sm text-center h-100",
    )


def empty_state(msg="No matching relationships for this selection."):
    return dbc.Alert(msg, color="light", className="text-muted border")


def _fmt(n):
    try:
        return f"{n:,.0f}"
    except (TypeError, ValueError):
        return str(n)


# ── Relationship graph (2D + 3D) controls, shared by both graph tabs ─────────
GRAPH_STYLESHEET = [
    {"selector": "node", "style": {
        "label": "data(label)",
        "font-size": "9px",
        "font-family": "Lato, Helvetica, Arial, sans-serif",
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

CANVAS_STYLE = {
    "width": "100%", "height": "68vh",
    "border": "1px solid #dee2e6", "borderRadius": "8px",
}


def graph_controls(p):
    """Filter controls shared by the 2D and 3D graph tabs; ids are prefixed
    so each tab's callbacks stay independent."""
    return dbc.Card(dbc.CardBody([
        dbc.Row([
            _control("Methodology", dcc.Dropdown(
                [{"label": "Base", "value": "base"}, {"label": "Merged (cross-modality)", "value": "merged"}],
                value="base", clearable=False, id=f"{p}-methodology-dd")),
            _control("Relationship types", dcc.Checklist(
                [{"label": f" {lbl}", "value": et} for et, lbl in gd.ETYPE_LABELS.items()],
                value=["trade", "campaign_finance"], id=f"{p}-etypes-cl",
                inputClassName="me-1", labelClassName="me-3 small")),
            _control("State", dcc.Dropdown(gd.STATE_OPTIONS, multi=True, id=f"{p}-state-dd")),
            _control("Party", dcc.Dropdown(["Democrat", "Republican", "Independent"], multi=True, id=f"{p}-party-dd")),
            _control("Chamber", dcc.Dropdown(["Both", "House", "Senate"], value="Both", clearable=False, id=f"{p}-chamber-dd")),
            _control("Company sector", dcc.Dropdown(gd.SECTOR_OPTIONS, multi=True, id=f"{p}-sector-dd")),
            _control("Focus politician", dcc.Dropdown(gd.POLITICIAN_OPTIONS, id=f"{p}-politician-dd", placeholder="All")),
            _control("Focus company", dcc.Dropdown(gd.COMPANY_OPTIONS, id=f"{p}-company-dd", placeholder="All")),
            _control("Min events", dcc.Input(type="number", value=1, min=1, id=f"{p}-minev-in",
                                             className="form-control")),
            _control("Max edges", dcc.Input(type="number", value=300, min=10, max=1500, step=10, id=f"{p}-maxedges-in",
                                            className="form-control")),
        ]),
        html.Div([
            html.Label("Years", className="small fw-bold text-muted mb-1"),
            dcc.RangeSlider(gd.YEAR_MIN, gd.YEAR_MAX, 1, value=[gd.YEAR_MIN, gd.YEAR_MAX],
                            marks={y: str(y) for y in range(gd.YEAR_MIN, gd.YEAR_MAX + 1, 5)},
                            tooltip={"placement": "bottom"}, id=f"{p}-years-sl"),
        ], className="mt-2"),
        html.Div(id=f"{p}-stats", className="small text-muted mt-2"),
    ]), className="mb-3 shadow-sm")


def graph_legend():
    return html.Div([
        html.Span("Edges: ", className="fw-bold small"),
        *[dbc.Badge([html.Span("● ", style={"color": c}), gd.ETYPE_LABELS[et]],
                    color="light", text_color="dark", className="me-1 border")
          for et, c in gd.ETYPE_COLORS.items()],
        html.Span("Nodes: ", className="fw-bold small ms-3"),
        dbc.Badge([html.Span("● ", style={"color": PARTY_COLORS["Democrat"]}), "Democrat"],
                  color="light", text_color="dark", className="me-1 border"),
        dbc.Badge([html.Span("● ", style={"color": PARTY_COLORS["Republican"]}), "Republican"],
                  color="light", text_color="dark", className="me-1 border"),
        html.Span("companies colored by sector, squares vs. circles", className="small text-muted ms-2"),
    ], className="mt-2")


def overview_panel(prefix):
    return html.Div(id=f"{prefix}-overview", className="mt-3")


def render_overview(overview):
    """Renders graph_data's _overview() dict as size/shape stat tiles plus a
    'major connections' list — the answer to 'how big/dense is this thing
    and what stands out' without requiring anyone to click a node."""
    if not overview:
        return ""
    tiles = dbc.Row([
        dbc.Col(stat_tile(_fmt(overview["n_politicians"]), "Politicians shown"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(overview["n_companies"]), "Companies shown"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(overview["n_edges_shown"]), "Relationships shown"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(overview["n_edges_total"]), "Relationships matching filters"), xs=6, md=3, className="mb-2"),
    ], className="g-2")
    top = overview["top"]
    if not top:
        return tiles
    chips = dbc.ListGroup([
        dbc.ListGroupItem([
            html.Span(f"{t['politician']} ", className="fw-bold"),
            html.Span("↔ "),
            html.Span(f"{t['company']} ", className="fw-bold"),
            dbc.Badge(t["etype_label"], color="secondary", className="ms-2 me-2"),
            html.Span(t["weight_desc"], className="text-muted small"),
        ], className="py-1 px-2")
        for t in top
    ], flush=True, className="mt-2 small")
    return html.Div([tiles, html.Div("Biggest connections in view:", className="small fw-bold text-muted mt-3 mb-1"), chips])


def render_graph_tab():
    return html.Div([
        graph_controls("g"),
        dbc.Row([
            dbc.Col(cyto.Cytoscape(
                id="g-cyto",
                layout={"name": "cose", "animate": False, "nodeRepulsion": 8000},
                stylesheet=GRAPH_STYLESHEET,
                style=CANVAS_STYLE,
            ), lg=9),
            dbc.Col(html.Div(id="g-detail", className="border rounded p-3 bg-white shadow-sm"), lg=3),
        ], className="g-3"),
        graph_legend(),
        overview_panel("g"),
    ])


def render_graph3d_tab():
    return html.Div([
        graph_controls("g3"),
        dbc.Row([
            dbc.Col(html.Div(id="g3-container",
                             style={**CANVAS_STYLE, "overflow": "hidden", "backgroundColor": "#0b0e1a"}), lg=9),
            dbc.Col(html.Div(id="g3-detail", className="border rounded p-3 bg-white shadow-sm"), lg=3),
        ], className="g-3"),
        html.Div([
            graph_legend(),
            html.Span("  ·  Drag to orbit, scroll to zoom, click nodes/edges for details.",
                      className="small text-muted"),
        ]),
        overview_panel("g3"),
        dcc.Store(id="g3-data"),
        dcc.Store(id="g3-tapped"),
        html.Div(id="g3-mounted", style={"display": "none"}),
    ])


# ── Profile tab: politician/committee <-> industry/sector ────────────────────
PROFILE_ETYPES_DEFAULT = list(gd.ETYPE_LABELS.keys())


def render_profile_tab():
    return html.Div([
        dbc.Card(dbc.CardBody([
            dbc.RadioItems(
                id="prof-mode", inline=True, value="politician", className="mb-3",
                inputClassName="me-1", labelClassName="me-4 fw-bold",
                options=[
                    {"label": " Look up a politician / committee", "value": "politician"},
                    {"label": " Look up an industry / sector", "value": "sector"},
                ],
            ),
            dbc.Row([
                dbc.Col(html.Div([
                    dbc.RadioItems(
                        id="prof-search-kind", inline=True, value="politician", className="mb-2",
                        inputClassName="me-1", labelClassName="me-3 small",
                        options=[{"label": " By politician", "value": "politician"},
                                 {"label": " By committee", "value": "committee"}],
                    ),
                    dcc.Dropdown(gd.POLITICIAN_OPTIONS, id="prof-politician-dd", placeholder="Choose a politician…"),
                    dcc.Dropdown(gd.COMMITTEE_OPTIONS, id="prof-committee-dd", placeholder="Choose a committee…",
                                style={"display": "none"}),
                ]), id="prof-person-col", xs=12, lg=6),
                dbc.Col(html.Div([
                    dcc.Dropdown(gd.SECTOR_OPTIONS, id="prof-sector-dd", placeholder="Choose a sector…", className="mb-2"),
                    dcc.Dropdown(gd.INDUSTRY_OPTIONS, id="prof-industry-dd", placeholder="…or narrow to an industry"),
                ]), id="prof-sector-col", xs=12, lg=6, style={"display": "none"}),
            ], className="mb-2"),
            dbc.Row([
                _control("Relationship types", dcc.Checklist(
                    [{"label": f" {lbl}", "value": et} for et, lbl in gd.ETYPE_LABELS.items()],
                    value=PROFILE_ETYPES_DEFAULT, id="prof-etypes-cl",
                    inputClassName="me-1", labelClassName="me-3 small")),
                _control("Top N", dcc.Input(type="number", value=15, min=5, max=50, step=5, id="prof-topn-in",
                                            className="form-control")),
            ]),
            html.Div([
                html.Label("Years", className="small fw-bold text-muted mb-1"),
                dcc.RangeSlider(gd.YEAR_MIN, gd.YEAR_MAX, 1, value=[gd.YEAR_MIN, gd.YEAR_MAX],
                                marks={y: str(y) for y in range(gd.YEAR_MIN, gd.YEAR_MAX + 1, 5)},
                                tooltip={"placement": "bottom"}, id="prof-years-sl"),
            ], className="mt-2"),
        ]), className="mb-3 shadow-sm"),
        html.Div(id="prof-output"),
    ])


def profile_bar(df, x, y, color=None, color_map=None, title=""):
    fig = px.bar(
        df.iloc[::-1], x=x, y=y, orientation="h",
        color=color, color_discrete_map=color_map,
        title=title,
    )
    fig.update_layout(
        showlegend=bool(color), height=max(320, 26 * len(df)),
        margin=dict(l=10, r=10, t=40, b=10), yaxis_title=None, xaxis_title="Events",
        plot_bgcolor="white",
    )
    if not color:
        fig.update_traces(marker_color=NEUTRAL_BAR)
    return fig


def render_politician_profile(p):
    header = dbc.CardBody([
        html.H4(p["label"]), html.Div(p["subtitle"], className="text-muted"),
    ])
    if p.get("empty"):
        return dbc.Card([header, dbc.CardBody(empty_state())])

    tiles = dbc.Row([
        dbc.Col(stat_tile(_fmt(p["total_events"]), "Total relationship events"), md=4, className="mb-2"),
        dbc.Col(stat_tile(_fmt(p["n_companies"]), "Companies connected to"), md=4, className="mb-2"),
        dbc.Col(stat_tile(_fmt(p["n_sectors"]), "Sectors touched"), md=4, className="mb-2"),
    ], className="g-2 mb-3")

    sec = p["sector_breakdown"]
    sec_fig = px.pie(sec, names="Sector", values="event_count", hole=0.45,
                     color="Sector", color_discrete_map=SECTOR_COLORS,
                     title="Share of activity by sector")
    sec_fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=360)

    comp = p["top_companies"]
    comp_fig = profile_bar(comp, "event_count", "Company", title="Top companies by connection strength")

    table = dbc.Table.from_dataframe(
        comp.rename(columns={"Company": "Company", "Sector": "Sector", "Industry": "Industry",
                             "event_count": "Events", "types": "Via"})
        [["Company", "Sector", "Industry", "Events", "Via"]],
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    return dbc.Card([
        header,
        dbc.CardBody([
            tiles,
            dbc.Row([
                dbc.Col(dcc.Graph(figure=comp_fig, config={"displayModeBar": False}), lg=7),
                dbc.Col(dcc.Graph(figure=sec_fig, config={"displayModeBar": False}), lg=5),
            ], className="g-3"),
            html.Div("Top companies", className="fw-bold mt-3 mb-1"),
            table,
        ]),
    ], className="shadow-sm")


def render_sector_profile(s):
    header = dbc.CardBody([
        html.H4(s["label"]), html.Div(s["subtitle"], className="text-muted"),
    ])
    if s.get("empty"):
        return dbc.Card([header, dbc.CardBody(empty_state())])

    tiles = dbc.Row([
        dbc.Col(stat_tile(_fmt(s["total_events"]), "Total relationship events"), md=4, className="mb-2"),
        dbc.Col(stat_tile(_fmt(s["n_politicians"]), "Politicians connected to"), md=4, className="mb-2"),
        dbc.Col(stat_tile(_fmt(s["n_companies"]), "Companies involved"), md=4, className="mb-2"),
    ], className="g-2 mb-3")

    party_fig = px.pie(s["party_breakdown"], names="Party", values="event_count", hole=0.45,
                       color="Party", color_discrete_map=PARTY_COLORS, title="Share of activity by party")
    party_fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=360)

    pol = s["top_politicians"]
    pol_fig = profile_bar(pol, "event_count", "Name", color="Party", color_map=PARTY_COLORS,
                          title="Top politicians by connection strength")

    table = dbc.Table.from_dataframe(
        pol.rename(columns={"Name": "Name", "Party": "Party", "State": "State", "Chamber": "Chamber",
                            "event_count": "Events", "types": "Via"})
        [["Name", "Party", "State", "Chamber", "Events", "Via"]],
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    return dbc.Card([
        header,
        dbc.CardBody([
            tiles,
            dbc.Row([
                dbc.Col(dcc.Graph(figure=pol_fig, config={"displayModeBar": False}), lg=7),
                dbc.Col(dcc.Graph(figure=party_fig, config={"displayModeBar": False}), lg=5),
            ], className="g-3"),
            html.Div("Top politicians", className="fw-bold mt-3 mb-1"),
            table,
        ]),
    ], className="shadow-sm")


# ── Trading Activity tab: frequency & size, by politician or by company ──────
def render_trading_tab():
    return html.Div([
        dbc.Card(dbc.CardBody([
            dbc.RadioItems(
                id="trd-mode", inline=True, value="politician", className="mb-3",
                inputClassName="me-1", labelClassName="me-4 fw-bold",
                options=[
                    {"label": " By politician / committee", "value": "politician"},
                    {"label": " By company / industry / sector", "value": "company"},
                ],
            ),
            dbc.Row([
                _control("State", dcc.Dropdown(gd.STATE_OPTIONS, multi=True, id="trd-state-dd")),
                _control("Party", dcc.Dropdown(["Democrat", "Republican", "Independent"], multi=True, id="trd-party-dd")),
                _control("Chamber", dcc.Dropdown(["Both", "House", "Senate"], value="Both", clearable=False, id="trd-chamber-dd")),
                _control("Committee", dcc.Dropdown(gd.COMMITTEE_OPTIONS, id="trd-committee-dd", placeholder="All")),
            ], id="trd-politician-controls"),
            dbc.Row([
                _control("Sector", dcc.Dropdown(gd.SECTOR_OPTIONS, multi=True, id="trd-sector-dd")),
                _control("Industry", dcc.Dropdown(gd.INDUSTRY_OPTIONS, multi=True, id="trd-industry-dd")),
            ], id="trd-company-controls", style={"display": "none"}),
            html.Div([
                html.Label("Years", className="small fw-bold text-muted mb-1"),
                dcc.RangeSlider(gd.YEAR_MIN, gd.YEAR_MAX, 1, value=[gd.YEAR_MIN, gd.YEAR_MAX],
                                marks={y: str(y) for y in range(gd.YEAR_MIN, gd.YEAR_MAX + 1, 5)},
                                tooltip={"placement": "bottom"}, id="trd-years-sl"),
            ], className="mt-2"),
        ]), className="mb-3 shadow-sm"),
        html.Div(id="trd-output"),
    ])


def render_trading_by_politician(df):
    if df.empty:
        return empty_state("No trades match this selection.")
    tiles = dbc.Row([
        dbc.Col(stat_tile(_fmt(df["trades"].sum()), "Total trades"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(df.shape[0]), "Politicians who traded"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(df["buys"].sum()), "Buy events", color=SECTOR_COLORS["Consumer Defensive"]), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(df["sells"].sum()), "Sell events", color="#c0392b"), xs=6, md=3, className="mb-2"),
    ], className="g-2 mb-3")

    top = df.sort_values("trades", ascending=False).head(20)
    fig = profile_bar(top, "trades", "Name", color="Party", color_map=PARTY_COLORS,
                      title="Most frequent traders (top 20)")

    scatter = px.scatter(
        df, x="trades", y="avg_size", color="Party", color_discrete_map=PARTY_COLORS,
        size="companies", hover_name="Name",
        labels={"trades": "Total trades", "avg_size": "Avg. trade size (bucket 0–10)", "companies": "Distinct companies"},
        title="Trade frequency vs. typical trade size",
    )
    scatter.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=420, plot_bgcolor="white")

    table_df = df.sort_values("trades", ascending=False).head(50).rename(columns={
        "Name": "Name", "Party": "Party", "State": "State", "Chamber": "Chamber",
        "trades": "Trades", "buys": "Buys", "sells": "Sells",
        "avg_size": "Avg. size (0–10)", "companies": "Companies traded",
    })
    table_df["Avg. size (0–10)"] = table_df["Avg. size (0–10)"].round(2)
    table = dbc.Table.from_dataframe(
        table_df[["Name", "Party", "State", "Chamber", "Trades", "Buys", "Sells", "Avg. size (0–10)", "Companies traded"]],
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    return html.Div([
        tiles,
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig, config={"displayModeBar": False}), lg=6),
            dbc.Col(dcc.Graph(figure=scatter, config={"displayModeBar": False}), lg=6),
        ], className="g-3"),
        html.Div("Trade size is an ordinal 0–10 bucket from the source data, not a dollar amount.",
                 className="small text-muted fst-italic mt-2"),
        html.Div("All traders in view", className="fw-bold mt-3 mb-1"),
        table,
    ])


def render_trading_by_company(df, sector_roll):
    if df.empty:
        return empty_state("No trades match this selection.")
    tiles = dbc.Row([
        dbc.Col(stat_tile(_fmt(df["trades"].sum()), "Total trades"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(df.shape[0]), "Companies traded"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(_fmt(df["politicians"].max()), "Most traders on one company"), xs=6, md=3, className="mb-2"),
        dbc.Col(stat_tile(round(df["avg_size"].mean(), 2), "Avg. trade size (0–10)"), xs=6, md=3, className="mb-2"),
    ], className="g-2 mb-3")

    top = df.sort_values("trades", ascending=False).head(20)
    fig = profile_bar(top, "trades", "Company", color="Sector", color_map=SECTOR_COLORS,
                      title="Most-traded companies (top 20)")

    roll_fig = profile_bar(sector_roll, "trades", "Sector", color="Sector", color_map=SECTOR_COLORS,
                           title="Total trades by sector")

    table_df = df.sort_values("trades", ascending=False).head(50).rename(columns={
        "Company": "Company", "Sector": "Sector", "Industry": "Industry",
        "trades": "Trades", "buys": "Buys", "sells": "Sells",
        "avg_size": "Avg. size (0–10)", "politicians": "Distinct traders",
    })
    table_df["Avg. size (0–10)"] = table_df["Avg. size (0–10)"].round(2)
    table = dbc.Table.from_dataframe(
        table_df[["Company", "Sector", "Industry", "Trades", "Buys", "Sells", "Avg. size (0–10)", "Distinct traders"]],
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    return html.Div([
        tiles,
        dbc.Row([
            dbc.Col(dcc.Graph(figure=fig, config={"displayModeBar": False}), lg=6),
            dbc.Col(dcc.Graph(figure=roll_fig, config={"displayModeBar": False}), lg=6),
        ], className="g-3"),
        html.Div("Trade size is an ordinal 0–10 bucket from the source data, not a dollar amount.",
                 className="small text-muted fst-italic mt-2"),
        html.Div("Most-traded companies in view", className="fw-bold mt-3 mb-1"),
        table,
    ])


# ── App shell / tab router ────────────────────────────────────────────────────
header = dbc.Navbar(
    dbc.Container([
        html.Div([
            html.Span("CongressCritters", className="fs-4 fw-bold text-white"),
            html.Div("Stock trades, lobbying, campaign finance & district ties between Congress and corporate America",
                     className="text-white-50 small"),
        ]),
    ], fluid=True),
    color="dark", dark=True, className="mb-3 py-2",
)

app.layout = dbc.Container([
    header,
    dbc.Tabs(id="tabs", active_tab="graph", className="mb-3", children=[
        dbc.Tab(label="Relationship Graph", tab_id="graph"),
        dbc.Tab(label="3D Graph", tab_id="graph3d"),
        dbc.Tab(label="Profile Explorer", tab_id="profile"),
        dbc.Tab(label="Trading Activity", tab_id="trading"),
    ]),
    html.Div(id="tab-content"),
], fluid=True, className="pb-4")


@callback(Output("tab-content", "children"), Input("tabs", "active_tab"))
def render_tab(tab):
    if tab == "graph":
        return render_graph_tab()
    if tab == "graph3d":
        return render_graph3d_tab()
    if tab == "profile":
        return render_profile_tab()
    if tab == "trading":
        return render_trading_tab()
    return empty_state()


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
        rows.append(html.P(f"Also connected via: {edge['cross_modality']}", className="fst-italic"))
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
    rows.append(dbc.Button("Focus on this node", id=focus_btn_id, n_clicks=0,
                           size="sm", color="primary", outline=True, className="mt-2"))
    return rows


_DETAIL_PLACEHOLDER = html.P("Click a node or edge for details.", className="text-muted")


@callback(
    Output("g-cyto", "elements"), Output("g-stats", "children"), Output("g-overview", "children"),
    _graph_inputs("g"),
)
def update_graph(methodology, etypes, *rest):
    if not etypes:
        return [], "Select at least one relationship type", ""
    elements, stats, overview = gd.get_subgraph(**_subgraph_kwargs(methodology, etypes, *rest))
    return elements, stats, render_overview(overview)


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


@callback(
    Output("g3-data", "data"), Output("g3-stats", "children"), Output("g3-overview", "children"),
    _graph_inputs("g3"),
)
def update_graph3d(methodology, etypes, *rest):
    if not etypes:
        return {"nodes": [], "links": []}, "Select at least one relationship type", ""
    data, stats, overview = gd.get_subgraph_3d(**_subgraph_kwargs(methodology, etypes, *rest))
    return data, stats, render_overview(overview)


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


# ── Profile tab callbacks ─────────────────────────────────────────────────────
@callback(
    Output("prof-person-col", "style"), Output("prof-sector-col", "style"),
    Input("prof-mode", "value"),
)
def toggle_profile_mode(mode):
    shown, hidden = {"display": "block"}, {"display": "none"}
    return (shown, hidden) if mode == "politician" else (hidden, shown)


@callback(
    Output("prof-politician-dd", "style"), Output("prof-committee-dd", "style"),
    Input("prof-search-kind", "value"),
)
def toggle_profile_search_kind(kind):
    shown, hidden = {"display": "block"}, {"display": "none"}
    return (shown, hidden) if kind == "politician" else (hidden, shown)


@callback(
    Output("prof-industry-dd", "options"),
    Input("prof-sector-dd", "value"),
)
def narrow_profile_industries(sector):
    if not sector:
        return gd.INDUSTRY_OPTIONS
    return gd.SECTOR_INDUSTRY_MAP.get(sector, [])


@callback(
    Output("prof-output", "children"),
    Input("prof-mode", "value"),
    Input("prof-search-kind", "value"),
    Input("prof-politician-dd", "value"),
    Input("prof-committee-dd", "value"),
    Input("prof-sector-dd", "value"),
    Input("prof-industry-dd", "value"),
    Input("prof-etypes-cl", "value"),
    Input("prof-years-sl", "value"),
    Input("prof-topn-in", "value"),
)
def update_profile(mode, search_kind, politician, committee, sector, industry, etypes, years, top_n):
    if not etypes:
        return empty_state("Select at least one relationship type.")
    top_n = top_n or 15

    if mode == "politician":
        if search_kind == "politician" and politician:
            result = gd.politician_profile(bioguide=politician, edge_types=etypes, year_range=years, top_n=top_n)
        elif search_kind == "committee" and committee:
            result = gd.politician_profile(committee=committee, edge_types=etypes, year_range=years, top_n=top_n)
        else:
            return empty_state("Choose a politician or committee above.")
        return render_politician_profile(result) if result else empty_state()

    if industry or sector:
        result = gd.sector_profile(sector=sector, industry=industry, edge_types=etypes, year_range=years, top_n=top_n)
        return render_sector_profile(result) if result else empty_state()
    return empty_state("Choose a sector or industry above.")


# ── Trading Activity tab callbacks ────────────────────────────────────────────
@callback(
    Output("trd-politician-controls", "style"), Output("trd-company-controls", "style"),
    Input("trd-mode", "value"),
)
def toggle_trading_mode(mode):
    shown, hidden = {"display": "flex"}, {"display": "none"}
    return (shown, hidden) if mode == "politician" else (hidden, shown)


@callback(
    Output("trd-output", "children"),
    Input("trd-mode", "value"),
    Input("trd-state-dd", "value"),
    Input("trd-party-dd", "value"),
    Input("trd-chamber-dd", "value"),
    Input("trd-committee-dd", "value"),
    Input("trd-sector-dd", "value"),
    Input("trd-industry-dd", "value"),
    Input("trd-years-sl", "value"),
)
def update_trading(mode, states, parties, chamber, committee, sectors, industries, years):
    if mode == "politician":
        df = gd.trading_by_politician(states=states, parties=parties, chamber=chamber,
                                      committee=committee, year_range=years)
        return render_trading_by_politician(df)
    df = gd.trading_by_company(sectors=sectors, industries=industries, year_range=years)
    roll = gd.trading_sector_rollup(year_range=years)
    if sectors:
        roll = roll[roll["Sector"].isin(sectors)]
    return render_trading_by_company(df, roll)


if __name__ == "__main__":
    app.run(debug=True)
