"""Server-side subgraph queries over the cached edge/node tables.

Everything here runs in Dash callbacks on the server; only the cytoscape
element list returned by get_subgraph() is sent to the browser, so views
are always filtered and capped.
"""

from pathlib import Path

import pandas as pd

import preprocess

preprocess.build()

CACHE = Path(__file__).parent / "cache"

EDGES = {v: pd.read_parquet(CACHE / f"edges_{v}.parquet") for v in ("base", "merged")}
POLITICIANS = pd.read_parquet(CACHE / "nodes_politicians.parquet").set_index("BioGuideID")
COMPANIES = pd.read_parquet(CACHE / "nodes_companies.parquet").set_index("Ticker")

ETYPE_LABELS = {
    "trade": "Stock trades",
    "lobbying": "Lobbying",
    "campaign_finance": "Campaign finance",
    "geographic": "District industry",
}
ETYPE_COLORS = {
    "trade": "#9467bd",
    "lobbying": "#ff7f0e",
    "campaign_finance": "#2ca02c",
    "geographic": "#8c8c8c",
}
PARTY_COLORS = {"Democrat": "#1f77b4", "Republican": "#d62728", "Independent": "#7f7f7f"}
SECTOR_COLORS = {
    "Basic Materials": "#8c6d31",
    "Communication Services": "#e377c2",
    "Consumer Cyclical": "#bcbd22",
    "Consumer Defensive": "#98df8a",
    "Energy": "#843c39",
    "Financial Services": "#17becf",
    "Healthcare": "#e7969c",
    "Industrials": "#7b4173",
    "Real Estate": "#ce6dbd",
    "Technology": "#3182bd",
    "Utilities": "#fdae6b",
}

YEAR_MIN = int(min(df["first_year"].min() for df in EDGES.values()))
YEAR_MAX = int(max(df["last_year"].max() for df in EDGES.values()))

# Options for the filter dropdowns (politician list restricted to ids with a
# real name so the dropdown isn't 40% raw BioGuideIDs).
STATE_OPTIONS = sorted(s for s in POLITICIANS["State"].unique() if s != "Unknown")
SECTOR_OPTIONS = sorted(s for s in COMPANIES["Sector"].unique() if s != "Unknown")
POLITICIAN_OPTIONS = [
    {"label": f"{row.Name} ({row.Party[:1]}-{row.State})", "value": bid}
    for bid, row in POLITICIANS[POLITICIANS["Name"] != POLITICIANS.index].sort_values("Name").iterrows()
]
COMPANY_OPTIONS = [
    {"label": f"{row.Company} ({tic})" if row.Company != tic else tic, "value": tic}
    for tic, row in COMPANIES.sort_values("Company").iterrows()
]


def _weight_desc(row) -> str:
    if row.etype == "trade":
        return f"{int(row.event_count)} trades ({int(row.buys)} buys / {int(row.sells)} sells)"
    if row.etype == "lobbying":
        return f"lobbying intensity {row.weight:.0f}"
    if row.etype == "campaign_finance":
        return f"${row.weight:,.0f} donated"
    return f"geo weight {row.weight:.0f}"


def _filter_edges(
    methodology="base",
    edge_types=("trade", "campaign_finance"),
    states=None,
    parties=None,
    chamber=None,
    sectors=None,
    politician=None,
    company=None,
    year_range=None,
    min_events=1,
    max_edges=300,
):
    df = EDGES[methodology]
    df = df[df["etype"].isin(edge_types)]

    if year_range:
        df = df[(df["last_year"] >= year_range[0]) & (df["first_year"] <= year_range[1])]
    if min_events > 1:
        df = df[df["event_count"] >= min_events]

    if states or parties or chamber:
        pols = POLITICIANS
        if states:
            pols = pols[pols["State"].isin(states)]
        if parties:
            pols = pols[pols["Party"].isin(parties)]
        if chamber and chamber != "Both":
            pols = pols[pols["Chamber"] == chamber]
        df = df[df["src"].isin(pols.index)]
    if sectors:
        df = df[df["dst"].isin(COMPANIES[COMPANIES["Sector"].isin(sectors)].index)]

    # Focus mode: ego network around an explicit selection.
    if politician:
        df = df[df["src"] == politician]
    if company:
        df = df[df["dst"] == company]

    total = len(df)
    df = df.sort_values("weight_pct", ascending=False).head(max_edges)
    return df, total


def _stats_line(shown, total, politician, company):
    stats = f"Showing {shown:,} of {total:,} matching relationships"
    if politician or company:
        stats += " (focused view)"
    return stats


def _politician_data(bid):
    p = POLITICIANS.loc[bid]
    return {
        "id": f"p:{bid}",
        "label": p["Name"],
        "kind": "politician",
        "bioguide": bid,
        "party": p["Party"],
        "state": p["State"],
        "chamber": p["Chamber"],
        "committees": p["Committees"],
        "color": PARTY_COLORS.get(p["Party"], "#7f7f7f"),
    }


def _company_data(tic):
    c = COMPANIES.loc[tic]
    return {
        "id": f"c:{tic}",
        "label": c["Company"] if len(str(c["Company"])) <= 28 else str(c["Company"])[:26] + "…",
        "kind": "company",
        "ticker": tic,
        "company": c["Company"],
        "sector": c["Sector"],
        "industry": c["Industry"],
        "color": SECTOR_COLORS.get(c["Sector"], "#aaaaaa"),
    }


def _edge_data(row, merged):
    data = {
        "etype": row.etype,
        "etype_label": ETYPE_LABELS[row.etype],
        "color": ETYPE_COLORS[row.etype],
        # 1.5-9px by within-type percentile, so a $3M donation and a
        # 60-contact lobbying pair both read as "heavy".
        "width": round(1.5 + 7.5 * row.weight_pct, 2),
        "event_count": int(row.event_count),
        "weight_desc": _weight_desc(row),
        "first": str(row.first_time.date()),
        "last": str(row.last_time.date()),
    }
    if merged:
        flags = []
        if row.m_lobby_flag:
            flags.append("lobbying")
        if row.m_camp_flag:
            flags.append("campaign finance")
        if row.m_geo_flag:
            flags.append("district industry")
        data["cross_modality"] = ", ".join(flags)
    return data


def get_subgraph(**kwargs):
    df, total = _filter_edges(**kwargs)
    merged = kwargs.get("methodology", "base") == "merged"

    elements = [{"data": _politician_data(bid)} for bid in df["src"].unique()]
    elements += [{"data": _company_data(tic)} for tic in df["dst"].unique()]
    for row in df.itertuples():
        data = _edge_data(row, merged)
        data["id"] = f"e:{row.etype}:{row.src}:{row.dst}"
        data["source"] = f"p:{row.src}"
        data["target"] = f"c:{row.dst}"
        elements.append({"data": data})

    stats = _stats_line(len(df), total, kwargs.get("politician"), kwargs.get("company"))
    return elements, stats


def get_subgraph_3d(**kwargs):
    """Same filtering as get_subgraph, shaped for 3d-force-graph:
    {nodes: [...], links: [...]}, with node size scaled by degree."""
    df, total = _filter_edges(**kwargs)
    merged = kwargs.get("methodology", "base") == "merged"

    src_deg = df["src"].value_counts()
    dst_deg = df["dst"].value_counts()

    nodes = []
    for bid in df["src"].unique():
        d = _politician_data(bid)
        d["size"] = 4 + 2 * float(src_deg[bid]) ** 0.5
        d["tooltip"] = f"{d['label']} — {d['party']}, {d['state']} ({d['chamber']})"
        nodes.append(d)
    for tic in df["dst"].unique():
        d = _company_data(tic)
        d["size"] = 2 + float(dst_deg[tic]) ** 0.5
        d["tooltip"] = f"{d['company']} ({tic}) — {d['sector']}"
        nodes.append(d)

    links = []
    for row in df.itertuples():
        data = _edge_data(row, merged)
        data["source"] = f"p:{row.src}"
        data["target"] = f"c:{row.dst}"
        data["width"] = round(data["width"] / 4, 2)  # cylinders read heavier than 2D lines
        links.append(data)

    stats = _stats_line(len(df), total, kwargs.get("politician"), kwargs.get("company"))
    return {"nodes": nodes, "links": links}, stats
