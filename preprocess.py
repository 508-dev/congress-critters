"""Build the cache/ directory the app serves from.

Aggregates the raw edge parquets into one row per (politician, company, edge
type) pair, keeps the individual stock trades (with their dates) for the
by-year and timeline views, and extracts small node-metadata lookup tables
from the 83MB ml_dataset CSV so the app never touches the large raw files at
request time.

Only trades carry real per-event dates. Upstream (temporal_data.py,
collapse_structural) collapses lobbying / campaign finance / district-industry
edges to one row per pair *before* writing these parquets, keeping just the
earliest ('time') and latest ('last_seen') event, so the most those types can
say about any given year is whether the relationship was active then.

Run directly (python preprocess.py) or let app.py invoke it on first start.
"""

from pathlib import Path

import pandas as pd

PROCESSED = Path(__file__).parent / "processed"
CACHE = Path(__file__).parent / "cache"

VARIANTS = {
    "base": "master_edges_parquet",
    "merged": "master_edges_parquet_merged",
}

# file stem -> (edge type label, weight column)
EDGE_TYPES = {
    "edges_trades": ("trade", "Trade_Size_USD"),
    "edges_lobbying": ("lobbying", "is_sponsorship"),
    "edges_camp_fin": ("campaign_finance", "Fin_Amt"),
    "edges_geo": ("geographic", "Geo_Weight"),
}

MERGED_FLAG_COLS = ["m_lobby_flag", "m_camp_flag", "m_geo_flag"]


def aggregate_edges(variant_dir: Path, merged: bool) -> pd.DataFrame:
    frames = []
    for stem, (etype, weight_col) in EDGE_TYPES.items():
        cols = ["src", "dst", "time", "last_seen", weight_col]
        if etype == "trade":
            cols.append("Transaction")
        if merged:
            cols += MERGED_FLAG_COLS
        df = pd.read_parquet(variant_dir / f"{stem}.parquet", columns=cols)

        agg = {
            "event_count": ("time", "size"),
            "weight": (weight_col, "sum"),
            "first_time": ("time", "min"),
            "last_time": ("last_seen", "max"),
        }
        if etype == "trade":
            # Transaction: 1 = purchase, 0 = sale (matches build_v2_summary counts).
            # Trade_Size_USD is an ordinal size bucket (0-10), so keep the mean
            # rather than pretending the sum is dollars.
            agg["buys"] = ("Transaction", "sum")
            agg["avg_size_bucket"] = (weight_col, "mean")
        if merged:
            for c in MERGED_FLAG_COLS:
                agg[c] = (c, "max")

        g = df.groupby(["src", "dst"], sort=False).agg(**agg).reset_index()
        if etype == "trade":
            g["sells"] = g["event_count"] - g["buys"]
            # For trades, bucket-sum is a poor magnitude signal; rank by count.
            g["weight"] = g["event_count"].astype("float64")
        g["etype"] = etype
        # Percentile of weight within its own type: comparable across types
        # with wildly different scales (dollars vs counts vs geo scores).
        g["weight_pct"] = g["weight"].rank(pct=True)
        frames.append(g)

    edges = pd.concat(frames, ignore_index=True)
    edges["first_year"] = edges["first_time"].dt.year.astype("int16")
    edges["last_year"] = edges["last_time"].dt.year.astype("int16")
    return edges


def trade_events(variant_dir: Path, merged: bool) -> pd.DataFrame:
    """One row per stock trade (src, dst, time, buy, size bucket), kept
    un-aggregated so year-range filters count actual trades in range and the
    company timeline can plot each trade on its date."""
    cols = ["src", "dst", "time", "Transaction", "Trade_Size_USD"]
    if merged:
        cols += MERGED_FLAG_COLS
    df = pd.read_parquet(variant_dir / "edges_trades.parquet", columns=cols)
    df = df.dropna(subset=["src", "dst", "time"])
    df = df.rename(columns={"Transaction": "buy", "Trade_Size_USD": "size_bucket"})
    # Transaction: 1 = purchase, 0 = sale (same mapping aggregate_edges uses).
    df["buy"] = df["buy"].fillna(0).astype("int8")
    df["size_bucket"] = df["size_bucket"].astype("float32")
    df["year"] = df["time"].dt.year.astype("int16")
    for c in MERGED_FLAG_COLS if merged else ():
        df[c] = df[c].astype("float32")
    return df.sort_values("time", ignore_index=True)


def build_node_lookups(edges: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    usecols = [
        "BioGuideID", "Name", "Party", "State", "Chamber", "Committees",
        "Matched_Ticker", "Company", "Sector", "Industry",
    ]
    ml = pd.read_csv(PROCESSED / "ml_dataset_continuous.csv", usecols=usecols)

    pols = (
        ml.sort_values("BioGuideID")
        .groupby("BioGuideID", sort=True)
        .agg(
            Name=("Name", "last"),
            Party=("Party", "last"),
            State=("State", "last"),
            Chamber=("Chamber", "last"),
            Committees=("Committees", "last"),
        )
        .reset_index()
    )

    comps = (
        ml.dropna(subset=["Matched_Ticker"])
        .groupby("Matched_Ticker", sort=True)
        .agg(
            Company=("Company", "last"),
            Sector=("Sector", "last"),
            Industry=("Industry", "last"),
        )
        .reset_index()
        .rename(columns={"Matched_Ticker": "Ticker"})
    )
    comps["Company"] = (
        comps["Company"]
        .fillna(comps["Ticker"])
        .str.replace(r"\s+(COMMON STOCK|CLASS [A-C])\.?$", "", regex=True, case=False)
        .str.strip()
    )

    # Ids that appear in edges but never in the trades-derived ml_dataset
    # (lobbying/geo/camp-fin reach ~4x more politicians): keep them with the
    # raw id as label so their edges still render.
    known_pols = set(pols["BioGuideID"])
    missing_pols = sorted(set(edges["src"]) - known_pols)
    if missing_pols:
        pols = pd.concat(
            [pols, pd.DataFrame({"BioGuideID": missing_pols, "Name": missing_pols})],
            ignore_index=True,
        )
    known_comps = set(comps["Ticker"])
    missing_comps = sorted(set(edges["dst"]) - known_comps)
    if missing_comps:
        comps = pd.concat(
            [comps, pd.DataFrame({"Ticker": missing_comps, "Company": missing_comps})],
            ignore_index=True,
        )

    for df, cols in ((pols, ["Party", "State", "Chamber"]), (comps, ["Sector", "Industry"])):
        for c in cols:
            df[c] = df[c].fillna("Unknown")
    pols["Committees"] = pols["Committees"].fillna("")
    return pols, comps


def build(force: bool = False) -> None:
    CACHE.mkdir(exist_ok=True)
    outputs = [CACHE / f"edges_{v}.parquet" for v in VARIANTS] + [
        CACHE / f"trades_{v}.parquet" for v in VARIANTS
    ] + [
        CACHE / "nodes_politicians.parquet",
        CACHE / "nodes_companies.parquet",
    ]
    if not force and all(p.exists() for p in outputs):
        print("cache/ already built, skipping (use --force to rebuild)")
        return

    base_edges = pd.DataFrame()
    for variant, dirname in VARIANTS.items():
        merged = variant == "merged"
        print(f"aggregating {dirname} ...")
        edges = aggregate_edges(PROCESSED / dirname, merged=merged)
        edges.to_parquet(CACHE / f"edges_{variant}.parquet", index=False)
        print(f"  {len(edges):,} aggregated edges -> cache/edges_{variant}.parquet")
        trades = trade_events(PROCESSED / dirname, merged=merged)
        trades.to_parquet(CACHE / f"trades_{variant}.parquet", index=False)
        print(f"  {len(trades):,} trade events -> cache/trades_{variant}.parquet")
        if variant == "base":
            base_edges = edges

    print("building node lookups from ml_dataset_continuous.csv ...")
    pols, comps = build_node_lookups(base_edges)
    pols.to_parquet(CACHE / "nodes_politicians.parquet", index=False)
    comps.to_parquet(CACHE / "nodes_companies.parquet", index=False)
    print(f"  {len(pols):,} politicians, {len(comps):,} companies")


if __name__ == "__main__":
    import sys

    build(force="--force" in sys.argv)
