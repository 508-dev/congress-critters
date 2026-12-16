import dash_bootstrap_components as dbc
import dash_cytoscape as cyto
from dash import (Dash, html, dcc, callback, clientside_callback,
                  ClientsideFunction, ctx, Output, Input, State, no_update)
import plotly.express as px

import graph_data as gd

# Switches dash-cytoscape to its bundle that includes fcose, which spreads
# big graphs out far better than the built-in cose.
cyto.load_extra_layouts()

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
BUY_COLOR, SELL_COLOR = "#27ae60", "#c0392b"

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

# fcose with label-aware spacing: nodes spread evenly instead of piling up
# around the hub companies (the built-in cose layout's failure mode here).
GRAPH_LAYOUT = {
    "name": "fcose", "animate": False, "quality": "default",
    "nodeRepulsion": 12000, "idealEdgeLength": 90, "nodeSeparation": 120,
    "gravity": 0.1, "gravityRange": 3.0,
    "nodeDimensionsIncludeLabels": True, "packComponents": True,
}

LOD_HELP = "Big graphs hide their edges while zoomed out; zoom in (or untick) to see them."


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
            _control("Focus politicians", dcc.Dropdown(gd.POLITICIAN_OPTIONS, multi=True, id=f"{p}-politician-dd",
                                                       placeholder="All — pick one or more to compare")),
            _control("Focus company", dcc.Dropdown(gd.COMPANY_OPTIONS, id=f"{p}-company-dd", placeholder="All")),
            _control("Min events", dcc.Input(type="number", value=1, min=1, id=f"{p}-minev-in",
                                             className="form-control")),
            _control("Max edges", dcc.Input(type="number", value=300, min=10, max=1500, step=10, id=f"{p}-maxedges-in",
                                            className="form-control")),
        ]),
        html.Div(dcc.Checklist(
            [{"label": " Hide edges when zoomed out", "value": "lod"}], value=["lod"], id=f"{p}-lod-cl",
            inputClassName="me-1", labelClassName="small"), title=LOD_HELP),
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
                layout=GRAPH_LAYOUT,
                stylesheet=GRAPH_STYLESHEET,
                style=CANVAS_STYLE,
            ), lg=9),
            dbc.Col(html.Div(id="g-detail", className="border rounded p-3 bg-white shadow-sm"), lg=3),
        ], className="g-3"),
        html.Div([
            graph_legend(),
            html.Div(id="g-lod-note", className="small text-muted fst-italic"),
        ]),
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
            html.Div(id="g3-lod-note", className="small text-muted fst-italic"),
        ]),
        overview_panel("g3"),
        dcc.Store(id="g3-data"),
        dcc.Store(id="g3-tapped"),
        html.Div(id="g3-mounted", style={"display": "none"}),
    ])


# ── Profile tab: politicians/committee <-> company/industry/sector ───────────
PROFILE_ETYPES_DEFAULT = list(gd.ETYPE_LABELS.keys())

# Trade_Size_USD buckets as disclosed (upstream size_map); 0 = not mapped.
SIZE_BUCKETS = {
    0: "unknown", 1: "$1K–15K", 2: "$15K–50K", 3: "$50K–100K", 4: "$100K–250K", 5: "$250K–500K",
    6: "$500K–1M", 7: "$1M–5M", 8: "$5M–25M", 9: "$25M–50M", 10: "over $50M",
}


def render_profile_tab():
    return html.Div([
        dbc.Card(dbc.CardBody([
            dbc.RadioItems(
                id="prof-mode", inline=True, value="politician", className="mb-3",
                inputClassName="me-1", labelClassName="me-4 fw-bold",
                options=[
                    {"label": " Look up politicians / a committee", "value": "politician"},
                    {"label": " Look up a company / industry / sector", "value": "sector"},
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
                    dcc.Dropdown(gd.POLITICIAN_OPTIONS, id="prof-politician-dd", multi=True,
                                 placeholder="Choose one or more politicians…"),
                    dcc.Dropdown(gd.COMMITTEE_OPTIONS, id="prof-committee-dd", placeholder="Choose a committee…",
                                 style={"display": "none"}),
                ]), id="prof-person-col", xs=12, lg=6),
                dbc.Col(html.Div([
                    dcc.Dropdown(gd.COMPANY_OPTIONS, id="prof-company-dd", className="mb-2",
                                 placeholder="Choose a company (shows its trade timeline)…"),
                    dcc.Dropdown(gd.SECTOR_OPTIONS, id="prof-sector-dd", placeholder="…or a sector", className="mb-2"),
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
    # Keep the ranking order when bars are split into one trace per color
    # (otherwise plotly groups them by party/sector instead of by size).
    fig.update_yaxes(categoryorder="array", categoryarray=df[y].iloc[::-1].tolist())
    return fig


def _graph(fig):
    return dcc.Graph(figure=fig, config={"displayModeBar": False})


def _section_title(text):
    return html.H5(text, className="mt-4 mb-2 border-bottom pb-1")


def by_year_section(by_year, counterparty_label, most_label):
    """'Activity by year': trades per year (stacked), structural relationships
    active per year, and the same numbers as an explicit year-by-year table."""
    if not by_year:
        return empty_state("No activity in the selected years.")
    table = by_year["table"]
    group_col = by_year["group_col"]
    struct_cols = by_year["structural_cols"]

    charts = []
    if by_year["has_trades"]:
        color_map = {"Sector": SECTOR_COLORS, "Party": PARTY_COLORS}.get(group_col)
        group_label = {"Name": "politician"}.get(group_col, group_col.lower())
        # Comparing politicians: a palette without party red/blue, so colors
        # don't read as party affiliation.
        fig = px.bar(by_year["trades_by_group"], x="year", y="trades", color=group_col,
                     color_discrete_map=color_map, color_discrete_sequence=px.colors.qualitative.Dark2,
                     title=f"Trades per year, by {group_label}")
        fig.update_layout(barmode="stack", legend_title=None, yaxis_title="Trades")
        charts.append(fig)
    if struct_cols:
        label_colors = {gd.ETYPE_LABELS[et]: c for et, c in gd.ETYPE_COLORS.items()}
        long = table.melt(id_vars="year", value_vars=struct_cols, var_name="Relationship", value_name="Active")
        fig = px.line(long, x="year", y="Active", color="Relationship", markers=True,
                      color_discrete_map=label_colors, title="Relationships active each year")
        fig.update_layout(legend_title=None, yaxis_title="Active relationships", yaxis_rangemode="tozero")
        charts.append(fig)
    years = (table["year"].min() - 0.5, table["year"].max() + 0.5)  # same span on both charts
    for fig in charts:
        fig.update_layout(height=360, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="white",
                          xaxis_title=None, xaxis_dtick=1, xaxis_range=years,
                          legend=dict(orientation="h", y=-0.15))

    cols = {"year": "Year"}
    if by_year["has_trades"]:
        cols.update({"trades": "Trades", "buys": "Buys", "sells": "Sells",
                     "counterparties": counterparty_label, "most_traded": most_label})
    cols.update({c: f"{c} (active)" for c in struct_cols})
    tbl = dbc.Table.from_dataframe(
        table[list(cols)].rename(columns=cols).sort_values("Year", ascending=False),
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    notes = []
    if by_year["has_trades"]:
        notes.append("Trades are counted in the year they were made.")
    if struct_cols:
        notes.append("Lobbying, campaign finance and district-industry ties are only recorded with the "
                     "date each relationship was first and last seen, so those columns count relationships "
                     "active in that year, not individual events.")
    return html.Div([
        dbc.Row([dbc.Col(_graph(f), lg=12 // len(charts)) for f in charts], className="g-3") if charts else "",
        html.Div(" ".join(notes), className="small text-muted fst-italic mt-1 mb-2"),
        tbl,
    ])


def company_timeline(timeline, n_traders):
    """Each trade in the company's stock as a point on its date, one row per
    politician (the most active traders, busiest at the top)."""
    df = timeline.assign(
        Trade=timeline["buy"].map({1: "Buy", 0: "Sell"}),
        Size=timeline["size_bucket"].round().astype(int).map(SIZE_BUCKETS),
        marker=timeline["size_bucket"].clip(lower=1),
    )
    order = df["Name"].value_counts().index.tolist()
    fig = px.scatter(
        df, x="time", y="Name", color="Trade", symbol="Trade", size="marker", size_max=11,
        color_discrete_map={"Buy": BUY_COLOR, "Sell": SELL_COLOR},
        symbol_map={"Buy": "triangle-up", "Sell": "triangle-down"},
        category_orders={"Name": order},
        hover_data={"time": "|%Y-%m-%d", "Size": True, "Party": True, "marker": False},
        title=(f"Trade timeline — {len(order)} most active of {n_traders:,} traders"
               if n_traders > len(order) else "Trade timeline"),
    )
    fig.update_traces(marker=dict(opacity=0.75, line=dict(width=0)))
    fig.update_layout(height=max(300, 30 * len(order) + 120), margin=dict(l=10, r=10, t=40, b=10),
                      plot_bgcolor="white", xaxis_title=None, yaxis_title=None, legend_title=None,
                      xaxis=dict(showgrid=True, gridcolor="#eee"), yaxis=dict(showgrid=True, gridcolor="#f3f3f3"))
    return html.Div([
        _graph(fig),
        html.Div("Marker size follows the disclosed trade-size bucket (a range, not an exact amount).",
                 className="small text-muted fst-italic"),
    ])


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
        comp.rename(columns={"event_count": "Events", "types": "Via"})
        [["Company", "Sector", "Industry", "Events", "Via"]],
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    return dbc.Card([
        header,
        dbc.CardBody([
            tiles,
            _section_title("Activity by year"),
            by_year_section(p["by_year"], counterparty_label="Companies traded", most_label="Most traded (trades)"),
            _section_title("Most connected companies"),
            dbc.Row([
                dbc.Col(_graph(comp_fig), lg=7),
                dbc.Col(_graph(sec_fig), lg=5),
            ], className="g-3"),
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
        dbc.Col(stat_tile(_fmt(s["n_traders"]), "Politicians who traded it")
                if s["timeline"] is not None else
                stat_tile(_fmt(s["n_companies"]), "Companies involved"), md=4, className="mb-2"),
    ], className="g-2 mb-3")

    party_fig = px.pie(s["party_breakdown"], names="Party", values="event_count", hole=0.45,
                       color="Party", color_discrete_map=PARTY_COLORS, title="Share of activity by party")
    party_fig.update_layout(margin=dict(l=10, r=10, t=40, b=10), height=360)

    pol = s["top_politicians"]
    pol_fig = profile_bar(pol, "event_count", "Name", color="Party", color_map=PARTY_COLORS,
                          title="Top politicians by connection strength")

    table = dbc.Table.from_dataframe(
        pol.rename(columns={"event_count": "Events", "types": "Via"})
        [["Name", "Party", "State", "Chamber", "Events", "Via"]],
        striped=True, bordered=False, hover=True, size="sm", responsive=True,
    )

    timeline = []
    if s["timeline"] is not None:
        timeline = [_section_title("Timeline"), company_timeline(s["timeline"], s["n_traders"])]

    return dbc.Card([
        header,
        dbc.CardBody([
            tiles,
            *timeline,
            _section_title("Activity by year"),
            by_year_section(s["by_year"], counterparty_label="Politicians trading", most_label="Most active traders"),
            _section_title("Most connected politicians"),
            dbc.Row([
                dbc.Col(_graph(pol_fig), lg=7),
                dbc.Col(_graph(party_fig), lg=5),
            ], className="g-3"),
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


# Level of detail for the 2D graph (assets/graph2d.js): drops the edges from
# the stylesheet while a big graph is zoomed out, entirely in the browser.
clientside_callback(
    ClientsideFunction(namespace="graph2d", function_name="lod"),
    Output("g-cyto", "stylesheet"), Output("g-lod-note", "children"),
    Input("g-cyto", "extent"), Input("g-lod-cl", "value"), Input("g-cyto", "elements"),
    State("g-cyto", "stylesheet"),
)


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
        return [node["bioguide"]], None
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
    Input("g3-lod-cl", "value"),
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
        return [node["bioguide"]], None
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
    Input("prof-company-dd", "value"),
    Input("prof-sector-dd", "value"),
    Input("prof-industry-dd", "value"),
    Input("prof-etypes-cl", "value"),
    Input("prof-years-sl", "value"),
    Input("prof-topn-in", "value"),
)
def update_profile(mode, search_kind, politicians, committee, company, sector, industry, etypes, years, top_n):
    if not etypes:
        return empty_state("Select at least one relationship type.")
    top_n = top_n or 15

    if mode == "politician":
        if search_kind == "politician" and politicians:
            result = gd.politician_profile(bioguides=politicians, edge_types=etypes, year_range=years, top_n=top_n)
        elif search_kind == "committee" and committee:
            result = gd.politician_profile(committee=committee, edge_types=etypes, year_range=years, top_n=top_n)
        else:
            return empty_state("Choose one or more politicians, or a committee, above.")
        return render_politician_profile(result) if result else empty_state()

    if company or industry or sector:
        result = gd.sector_profile(sector=sector, industry=industry, ticker=company,
                                   edge_types=etypes, year_range=years, top_n=top_n)
        return render_sector_profile(result) if result else empty_state()
    return empty_state("Choose a company, sector or industry above.")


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
