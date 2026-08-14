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

# Committee name -> member BioGuideIDs, parsed from the ';'-joined Committees
# column. Used by the Profile tab (search by committee) and the Trading
# Activity tab (filter by committee).
def _committee_members_map():
    m = {}
    for bid, coms in POLITICIANS["Committees"].items():
        for c in str(coms).split(";"):
            c = c.strip()
            if c:
                m.setdefault(c, []).append(bid)
    return m

COMMITTEE_MEMBERS = _committee_members_map()
COMMITTEE_OPTIONS = sorted(COMMITTEE_MEMBERS)

INDUSTRY_OPTIONS = sorted(i for i in COMPANIES["Industry"].unique() if i != "Unknown")
SECTOR_INDUSTRY_MAP = {
    s: sorted(g["Industry"].unique())
    for s, g in COMPANIES[COMPANIES["Sector"] != "Unknown"].groupby("Sector")
}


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


def _overview(df, total):
    """Size/shape summary for the 'just curious about the graph' use case:
    node counts plus the heaviest few relationships currently in view."""
    return {
        "n_politicians": int(df["src"].nunique()),
        "n_companies": int(df["dst"].nunique()),
        "n_edges_shown": len(df),
        "n_edges_total": int(total),
        "top": top_relationships(df, 5),
    }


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
    return elements, stats, _overview(df, total)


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
    return {"nodes": nodes, "links": links}, stats, _overview(df, total)


def top_relationships(df, n=5):
    """Heaviest n relationships in an already-filtered edge frame, for the
    'what are the major connections' overview callout."""
    if df.empty:
        return []
    top = df.sort_values("weight_pct", ascending=False).head(n)
    out = []
    for row in top.itertuples():
        pol = POLITICIANS.loc[row.src, "Name"] if row.src in POLITICIANS.index else row.src
        comp = COMPANIES.loc[row.dst, "Company"] if row.dst in COMPANIES.index else row.dst
        out.append({
            "politician": pol, "company": comp,
            "etype_label": ETYPE_LABELS[row.etype],
            "weight_desc": _weight_desc(row),
        })
    return out


# ── Profile tab: politician/committee <-> industry/sector ────────────────────
# Both directions of "who is this connected to" share the same shape: filter
# the base edge table down to one side's population, then roll the other
# side up by company and by sector. Cross-modality methodology doesn't
# change these counts (only the merged dataset's extra flag columns do), so
# profiles always read from the base edge table.
_BASE_EDGES = EDGES["base"]


def _profile_edges(edge_types, year_range):
    df = _BASE_EDGES
    if edge_types:
        df = df[df["etype"].isin(edge_types)]
    if year_range:
        df = df[(df["last_year"] >= year_range[0]) & (df["first_year"] <= year_range[1])]
    return df


def politician_profile(bioguide=None, committee=None, edge_types=None, year_range=None, top_n=15):
    """Companies/sectors a politician (or every member of a committee) is
    most connected to, across the selected relationship types."""
    df = _profile_edges(edge_types, year_range)
    if committee:
        members = set(COMMITTEE_MEMBERS.get(committee, []))
        df = df[df["src"].isin(members)]
        label, subtitle = committee, f"Committee — {len(members):,} members"
    elif bioguide and bioguide in POLITICIANS.index:
        df = df[df["src"] == bioguide]
        p = POLITICIANS.loc[bioguide]
        label, subtitle = p["Name"], f"{p['Party']} — {p['State']} ({p['Chamber']})"
    else:
        return None

    if df.empty:
        return {"label": label, "subtitle": subtitle, "empty": True}

    comp = df.merge(COMPANIES[["Company", "Sector", "Industry"]], left_on="dst", right_index=True, how="left")

    by_company = (
        comp.groupby(["dst", "Company", "Sector", "Industry"], sort=False)
        .agg(event_count=("event_count", "sum"), types=("etype", lambda s: ", ".join(sorted(set(s)))))
        .reset_index()
        .sort_values("event_count", ascending=False)
    )
    by_sector = (
        comp[comp["Sector"] != "Unknown"]
        .groupby("Sector", sort=False)["event_count"].sum()
        .reset_index().sort_values("event_count", ascending=False)
    )

    return {
        "label": label, "subtitle": subtitle, "empty": False,
        "total_events": int(df["event_count"].sum()),
        "n_companies": int(comp["dst"].nunique()),
        "n_sectors": int(by_sector.shape[0]),
        "top_companies": by_company.head(top_n),
        "sector_breakdown": by_sector,
    }


def sector_profile(sector=None, industry=None, edge_types=None, year_range=None, top_n=15):
    """Politicians a sector/industry's companies are most connected to."""
    if industry:
        tickers = COMPANIES[COMPANIES["Industry"] == industry].index
        label, subtitle = industry, f"Industry — {len(tickers):,} companies"
    elif sector:
        tickers = COMPANIES[COMPANIES["Sector"] == sector].index
        label, subtitle = sector, f"Sector — {len(tickers):,} companies"
    else:
        return None

    df = _profile_edges(edge_types, year_range)
    df = df[df["dst"].isin(tickers)]
    if df.empty:
        return {"label": label, "subtitle": subtitle, "empty": True}

    pol = df.merge(POLITICIANS[["Name", "Party", "State", "Chamber"]], left_on="src", right_index=True, how="left")
    pol = pol[pol["Name"] != pol["src"]]  # drop unnamed ids (no ml_dataset match)

    by_pol = (
        pol.groupby(["src", "Name", "Party", "State", "Chamber"], sort=False)
        .agg(event_count=("event_count", "sum"), types=("etype", lambda s: ", ".join(sorted(set(s)))))
        .reset_index()
        .sort_values("event_count", ascending=False)
    )
    by_party = pol.groupby("Party", sort=False)["event_count"].sum().reset_index().sort_values("event_count", ascending=False)
    by_chamber = pol.groupby("Chamber", sort=False)["event_count"].sum().reset_index().sort_values("event_count", ascending=False)

    return {
        "label": label, "subtitle": subtitle, "empty": False,
        "total_events": int(df["event_count"].sum()),
        "n_politicians": int(by_pol.shape[0]),
        "n_companies": int(df["dst"].nunique()),
        "top_politicians": by_pol.head(top_n),
        "party_breakdown": by_party,
        "chamber_breakdown": by_chamber,
    }


# ── Trading Activity tab: frequency & size stats, not dollar totals ──────────
# Trade_Size_USD is an ordinal 0-10 bucket, not a dollar amount (see
# preprocess.py), so "size" below always means that bucket, weighted by
# event count so a pair with 1 trade doesn't count as much as a pair with 50.
_TRADES = _BASE_EDGES[_BASE_EDGES["etype"] == "trade"].copy()
_TRADES["size_weighted"] = _TRADES["avg_size_bucket"] * _TRADES["event_count"]


def _trade_filter(df, year_range):
    if year_range:
        df = df[(df["last_year"] >= year_range[0]) & (df["first_year"] <= year_range[1])]
    return df


def trading_by_politician(states=None, parties=None, chamber=None, committee=None, year_range=None):
    """One row per politician: trade count, buy/sell split, event-weighted
    avg size bucket, and how many distinct companies they traded."""
    df = _trade_filter(_TRADES, year_range)
    g = (
        df.groupby("src", sort=False)
        .agg(trades=("event_count", "sum"), buys=("buys", "sum"), sells=("sells", "sum"),
             size_weighted=("size_weighted", "sum"), companies=("dst", "nunique"),
             first_year=("first_year", "min"), last_year=("last_year", "max"))
        .reset_index()
    )
    g["avg_size"] = g["size_weighted"] / g["trades"]
    g = g.merge(POLITICIANS[["Name", "Party", "State", "Chamber", "Committees"]],
               left_on="src", right_index=True, how="left")
    g = g[g["Name"] != g["src"]]  # named politicians only

    if states:
        g = g[g["State"].isin(states)]
    if parties:
        g = g[g["Party"].isin(parties)]
    if chamber and chamber != "Both":
        g = g[g["Chamber"] == chamber]
    if committee:
        members = set(COMMITTEE_MEMBERS.get(committee, []))
        g = g[g["src"].isin(members)]

    return g.sort_values("trades", ascending=False).drop(columns=["size_weighted"])


def trading_by_company(sectors=None, industries=None, year_range=None):
    """One row per company: trade count, buy/sell split, event-weighted avg
    size bucket, and how many distinct politicians traded it."""
    df = _trade_filter(_TRADES, year_range)
    g = (
        df.groupby("dst", sort=False)
        .agg(trades=("event_count", "sum"), buys=("buys", "sum"), sells=("sells", "sum"),
             size_weighted=("size_weighted", "sum"), politicians=("src", "nunique"),
             first_year=("first_year", "min"), last_year=("last_year", "max"))
        .reset_index()
    )
    g["avg_size"] = g["size_weighted"] / g["trades"]
    g = g.merge(COMPANIES[["Company", "Sector", "Industry"]], left_on="dst", right_index=True, how="left")

    if sectors:
        g = g[g["Sector"].isin(sectors)]
    if industries:
        g = g[g["Industry"].isin(industries)]

    return g.sort_values("trades", ascending=False).drop(columns=["size_weighted"])


def trading_sector_rollup(year_range=None):
    """Trade volume by sector, for the 'which sectors get traded most' bar."""
    df = _trade_filter(_TRADES, year_range)
    df = df.merge(COMPANIES[["Sector"]], left_on="dst", right_index=True, how="left")
    df = df[df["Sector"] != "Unknown"]
    g = (
        df.groupby("Sector", sort=False)
        .agg(trades=("event_count", "sum"), companies=("dst", "nunique"), politicians=("src", "nunique"),
             size_weighted=("size_weighted", "sum"))
        .reset_index()
    )
    g["avg_size"] = g["size_weighted"] / g["trades"]
    return g.sort_values("trades", ascending=False).drop(columns=["size_weighted"])
