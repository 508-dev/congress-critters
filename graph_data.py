"""Server-side subgraph queries over the cached edge/node tables.

Everything here runs in Dash callbacks on the server; only the cytoscape
element list returned by get_subgraph() is sent to the browser, so views
are always filtered and capped.
"""

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

import preprocess

preprocess.build()

CACHE = Path(__file__).parent / "cache"

EDGES = {v: pd.read_parquet(CACHE / f"edges_{v}.parquet") for v in preprocess.VARIANTS}
# Lobbying / campaign finance / district-industry pairs. Upstream collapses
# these to one row per pair (first + last seen), so a year filter can only ask
# "was this relationship active in the range?" — see _active_in().
STRUCTURAL = {v: df[df["etype"] != "trade"] for v, df in EDGES.items()}
# Individual stock trades with real dates: year filters count actual trades
# in range (trade_pairs), and the by-year / timeline views read these directly.
TRADES = {v: pd.read_parquet(CACHE / f"trades_{v}.parquet") for v in preprocess.VARIANTS}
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


def _as_list(value):
    """Dropdowns hand back None, a single value, or a list (multi=True)."""
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


def _active_in(df, year_range):
    """Structural pairs whose first..last-seen span overlaps the year range."""
    if not year_range:
        return df
    return df[(df["last_year"] >= year_range[0]) & (df["first_year"] <= year_range[1])]


def trades_in_range(methodology="base", year_range=None):
    """Individual trades dated inside the year range (inclusive)."""
    df = TRADES[methodology]
    if year_range:
        df = df[df["year"].between(year_range[0], year_range[1])]
    return df


@lru_cache(maxsize=32)
def _trade_pairs(methodology, y0, y1):
    ev = trades_in_range(methodology, (y0, y1) if y0 is not None else None)
    agg = {
        "event_count": ("time", "size"),
        "buys": ("buy", "sum"),
        "size_sum": ("size_bucket", "sum"),
        "first_time": ("time", "min"),
        "last_time": ("time", "max"),
    }
    if methodology == "merged":
        for c in preprocess.MERGED_FLAG_COLS:
            agg[c] = (c, "max")
    g = ev.groupby(["src", "dst"], sort=False).agg(**agg).reset_index()
    g["sells"] = g["event_count"] - g["buys"]
    g["avg_size_bucket"] = g["size_sum"] / g["event_count"]
    # Same conventions as preprocess.aggregate_edges: trades rank by count,
    # and the percentile is within trades (here: within trades in range).
    g["weight"] = g["event_count"].astype("float64")
    g["etype"] = "trade"
    g["weight_pct"] = g["weight"].rank(pct=True)
    g["first_year"] = g["first_time"].dt.year.astype("int16")
    g["last_year"] = g["last_time"].dt.year.astype("int16")
    return g.drop(columns=["size_sum"])


def trade_pairs(methodology="base", year_range=None):
    """Trades rolled up to one row per (politician, company), counting only
    trades dated inside year_range. Same columns as the trade rows in EDGES.
    Cached per (methodology, range); callers must not mutate the result."""
    y0, y1 = (int(year_range[0]), int(year_range[1])) if year_range else (None, None)
    return _trade_pairs(methodology, y0, y1)


def edges_in_range(methodology="base", edge_types=tuple(ETYPE_LABELS), year_range=None):
    """Pair-level edges for the selected types: trades counted within the
    range, structural relationships kept if active at any point in it."""
    parts = []
    structural = [t for t in edge_types if t != "trade"]
    if structural:
        s = STRUCTURAL[methodology]
        parts.append(_active_in(s[s["etype"].isin(structural)], year_range))
    if "trade" in edge_types:
        parts.append(trade_pairs(methodology, year_range))
    if not parts:
        return EDGES[methodology].iloc[0:0]
    return pd.concat(parts, ignore_index=True) if len(parts) > 1 else parts[0]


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
    df = edges_in_range(methodology, edge_types, year_range)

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

    # Focus mode: ego network around an explicit selection (one or more
    # politicians, so their networks can be compared side by side).
    politicians = _as_list(politician)
    if politicians:
        df = df[df["src"].isin(politicians)]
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


# ── Profile tab: politician/committee <-> company/industry/sector ────────────
# Both directions of "who is this connected to" share the same shape: narrow
# the pair-level edges down to one side's population, then roll the other
# side up by company and by sector. Cross-modality methodology doesn't change
# these counts (only the merged dataset's extra flag columns do), so profiles
# always read from the base tables.
#
# "Events" keeps its graph-tab meaning: trades are counted individually (only
# those dated inside the year range); each structural relationship counts once.


def _profile_pairs(edge_types, year_range):
    return edges_in_range("base", edge_types or tuple(ETYPE_LABELS), year_range)


def _profile_trades(edge_types, year_range):
    if edge_types and "trade" not in edge_types:
        return TRADES["base"].iloc[0:0]
    return trades_in_range("base", year_range)


def _short(name, n=28):
    name = str(name)
    return name if len(name) <= n else name[: n - 1] + "…"


def _year_span(year_range, trades, structural):
    """Years for a by-year view: the selected range, trimmed to the years the
    selection actually has any activity in."""
    lo, hi = year_range or (YEAR_MIN, YEAR_MAX)
    firsts, lasts = [], []
    if not trades.empty:
        firsts.append(int(trades["year"].min()))
        lasts.append(int(trades["year"].max()))
    if not structural.empty:
        firsts.append(int(structural["first_year"].min()))
        lasts.append(int(structural["last_year"].max()))
    if not firsts:
        return []
    return list(range(max(lo, min(firsts)), min(hi, max(lasts)) + 1))


def activity_by_year(trades, structural, structural_types, year_range, other_name, group_col):
    """Year-by-year activity for one profile selection.

    trades     -- individual trades already narrowed to the selection, with an
                  `other_name` column (the counterparty to list per year) and a
                  `group_col` column (what to stack the per-year bars by).
    structural -- structural pairs (first_year/last_year) for the selection.

    Trades are real per-year counts. Structural relationships only have first
    and last-seen dates, so for those the table counts relationships *active*
    in each year (first_year <= year <= last_year), not events.
    """
    years = _year_span(year_range, trades, structural)
    if not years:
        return None
    table = pd.DataFrame(index=pd.Index(years, name="year"))

    if not trades.empty:
        per_year = trades.groupby("year").agg(
            trades=("time", "size"), buys=("buy", "sum"), counterparties=(other_name, "nunique"))
        per_year["sells"] = per_year["trades"] - per_year["buys"]
        top = trades.groupby(["year", other_name]).size().rename("n").reset_index()
        top = top.sort_values(["year", "n"], ascending=[True, False]).groupby("year").head(3)
        top["s"] = top[other_name].map(_short) + " (" + top["n"].astype(str) + ")"
        per_year["most_traded"] = top.groupby("year")["s"].agg(", ".join)
        table = table.join(per_year)
        by_group = trades.groupby(["year", group_col]).size().rename("trades").reset_index()
    else:
        by_group = pd.DataFrame(columns=["year", group_col, "trades"])

    for col in ("trades", "buys", "sells", "counterparties"):
        table[col] = table[col].fillna(0).astype(int) if col in table else 0
    table["most_traded"] = table["most_traded"].fillna("") if "most_traded" in table else ""

    structural_cols = []
    for et in structural_types:
        s = structural[structural["etype"] == et]
        first, last = s["first_year"].to_numpy(), s["last_year"].to_numpy()
        label = ETYPE_LABELS[et]
        table[label] = [int(np.count_nonzero((first <= y) & (last >= y))) for y in years]
        structural_cols.append(label)

    return {
        "table": table.reset_index(),
        "trades_by_group": by_group,
        "group_col": group_col,
        "structural_cols": structural_cols,
        "has_trades": not trades.empty,
    }


def _structural_types(edge_types):
    return [t for t in (edge_types or ETYPE_LABELS) if t != "trade"]


def politician_profile(bioguides=None, committee=None, edge_types=None, year_range=None, top_n=15):
    """Companies/sectors one or more politicians (or every member of a
    committee) are most connected to, plus their activity year by year."""
    if committee:
        members = set(COMMITTEE_MEMBERS.get(committee, []))
        label, subtitle = committee, f"Committee — {len(members):,} members"
    else:
        ids = [b for b in _as_list(bioguides) if b in POLITICIANS.index]
        if not ids:
            return None
        members = set(ids)
        if len(ids) == 1:
            p = POLITICIANS.loc[ids[0]]
            label, subtitle = p["Name"], f"{p['Party']} — {p['State']} ({p['Chamber']})"
        else:
            names = POLITICIANS.loc[ids, "Name"].tolist()
            label = f"{len(ids)} politicians"
            subtitle = ", ".join(names[:6]) + (f" + {len(names) - 6} more" if len(names) > 6 else "")

    df = _profile_pairs(edge_types, year_range)
    df = df[df["src"].isin(members)]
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

    trades = _profile_trades(edge_types, year_range)
    trades = trades[trades["src"].isin(members)]
    trades = (trades.merge(COMPANIES[["Company", "Sector"]], left_on="dst", right_index=True, how="left")
                    .merge(POLITICIANS[["Name"]], left_on="src", right_index=True, how="left"))
    # Several named politicians: stack each year's trades by who made them,
    # so they can be compared. One person or a committee: by sector traded.
    group_col = "Name" if not committee and len(members) > 1 else "Sector"
    by_year = activity_by_year(trades, df[df["etype"] != "trade"], _structural_types(edge_types),
                               year_range, other_name="Company", group_col=group_col)

    return {
        "label": label, "subtitle": subtitle, "empty": False,
        "total_events": int(df["event_count"].sum()),
        "n_companies": int(comp["dst"].nunique()),
        "n_sectors": int(by_sector.shape[0]),
        "top_companies": by_company.head(top_n),
        "sector_breakdown": by_sector,
        "by_year": by_year,
    }


def sector_profile(sector=None, industry=None, ticker=None, edge_types=None, year_range=None, top_n=15):
    """Politicians a company / industry / sector is most connected to, plus
    activity year by year; for a single company, also a trade timeline."""
    if ticker and ticker in COMPANIES.index:
        c = COMPANIES.loc[ticker]
        tickers = pd.Index([ticker])
        label, subtitle = c["Company"], f"{ticker} — {c['Sector']} / {c['Industry']}"
    elif industry:
        tickers = COMPANIES[COMPANIES["Industry"] == industry].index
        label, subtitle = industry, f"Industry — {len(tickers):,} companies"
    elif sector:
        tickers = COMPANIES[COMPANIES["Sector"] == sector].index
        label, subtitle = sector, f"Sector — {len(tickers):,} companies"
    else:
        return None

    df = _profile_pairs(edge_types, year_range)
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

    trades = _profile_trades(edge_types, year_range)
    trades = trades[trades["dst"].isin(tickers)]
    trades = trades.merge(POLITICIANS[["Name", "Party"]], left_on="src", right_index=True, how="left")
    by_year = activity_by_year(trades, df[df["etype"] != "trade"], _structural_types(edge_types),
                               year_range, other_name="Name", group_col="Party")

    timeline = None
    if ticker and not trades.empty:
        # One row per trade for the company timeline, limited to the top_n
        # most active traders so the y-axis stays readable.
        top_traders = trades["src"].value_counts().head(top_n).index
        timeline = trades[trades["src"].isin(top_traders)][["time", "Name", "Party", "buy", "size_bucket"]]

    return {
        "label": label, "subtitle": subtitle, "empty": False,
        "total_events": int(df["event_count"].sum()),
        "n_politicians": int(by_pol.shape[0]),
        "n_companies": int(df["dst"].nunique()),
        "top_politicians": by_pol.head(top_n),
        "party_breakdown": by_party,
        "chamber_breakdown": by_chamber,
        "by_year": by_year,
        "timeline": timeline,
        "n_traders": int(trades["src"].nunique()),
    }


# ── Trading Activity tab: frequency & size stats, not dollar totals ──────────
# Trade_Size_USD is an ordinal 0-10 bucket, not a dollar amount (see
# preprocess.py), so "size" below always means the mean bucket across the
# individual trades in range.


def _trade_rollup(df, by, distinct_col, distinct_name):
    g = (
        df.groupby(by, sort=False)
        .agg(trades=("time", "size"), buys=("buy", "sum"), avg_size=("size_bucket", "mean"),
             **{distinct_name: (distinct_col, "nunique")},
             first_year=("year", "min"), last_year=("year", "max"))
        .reset_index()
    )
    g["sells"] = g["trades"] - g["buys"]
    g["avg_size"] = g["avg_size"].astype("float64")  # size_bucket is stored as float32
    return g


def trading_by_politician(states=None, parties=None, chamber=None, committee=None, year_range=None):
    """One row per politician: trade count, buy/sell split, avg size bucket,
    and how many distinct companies they traded (trades dated in range only)."""
    g = _trade_rollup(trades_in_range("base", year_range), "src", "dst", "companies")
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

    return g.sort_values("trades", ascending=False)


def trading_by_company(sectors=None, industries=None, year_range=None):
    """One row per company: trade count, buy/sell split, avg size bucket,
    and how many distinct politicians traded it (trades dated in range only)."""
    g = _trade_rollup(trades_in_range("base", year_range), "dst", "src", "politicians")
    g = g.merge(COMPANIES[["Company", "Sector", "Industry"]], left_on="dst", right_index=True, how="left")

    if sectors:
        g = g[g["Sector"].isin(sectors)]
    if industries:
        g = g[g["Industry"].isin(industries)]

    return g.sort_values("trades", ascending=False)


def trading_sector_rollup(year_range=None):
    """Trade volume by sector, for the 'which sectors get traded most' bar."""
    df = trades_in_range("base", year_range)
    df = df.merge(COMPANIES[["Sector"]], left_on="dst", right_index=True, how="left")
    df = df[df["Sector"] != "Unknown"]
    g = (
        df.groupby("Sector", sort=False)
        .agg(trades=("time", "size"), companies=("dst", "nunique"), politicians=("src", "nunique"),
             avg_size=("size_bucket", "mean"))
        .reset_index()
    )
    g["avg_size"] = g["avg_size"].astype("float64")
    return g.sort_values("trades", ascending=False)
