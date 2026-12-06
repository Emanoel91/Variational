import base64
import io
import json
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

# ─────────────────────────────── Config ───────────────────────────────
LOGO_URL = "https://images.cryptorank.io/coins/150x150.variational1729696909932.png"
WEBSITE_URL = "https://www.variational.io/"
X_URL = "https://x.com/variational_io"

PRIMARY = "#4898f5"          # theme colour (cards, boxes, single-colour charts)
GREEN, RED = "#54a24b", "#e45756"
PALETTE = [PRIMARY, "#f58518", "#54a24b", "#e45756", "#b279a2", "#72b7b2", "#eeca3b", "#9d755d", "#bab0ac"]

BASE = "https://api.entropydata.co/public/sites/variational.entropyadvisors.com/charts"
K1 = "bwwVrJvQIRboW7ygNyG6Xt"
K2 = "rJDnARiPIZpYaHGSj78F0y"
# name: (chart id, v, key, limit)
ENDPOINTS = {
    "volume_oi":   ("87aae76e-43d9-4f35-a414-8ceadfc38a2d", 1706, K1, 100000),
    "long_short":  ("cde50169-ec15-418e-a5a0-bba0f0d87cbc", 1689, K1, 100000),
    "slippage":    ("6bacf209-768d-4a87-8af3-2cb073feebb7", 1676, K1, 100000),
    "tradfi_vol":  ("c08dbd64-ad91-4cae-aa49-b97e5c6a14bc", 2666, K1, 100000),
    "tradfi_oi":   ("3011b4f3-8d1b-48e4-b0dd-4f785660197f", 1676, K1, 100000),
    "tvl":         ("0b31ff93-eb83-425c-8fe6-1dd22ea24033", 1689, K2, 100000),
    "accounts":    ("dd8e4922-e842-4c9c-8a24-1577baea1d77", 1419, K2, 100000),
    "flows":       ("b3e2b1ab-3d80-4c8d-8557-24204600101e", 1691, K2, 100000),
    "pool_states": ("aff12ab3-647f-4172-934e-165ac883483f", 1661, K2, 100000),
    "top_pools":   ("420c72df-47e0-4e7a-8e76-79db51149c81", 1680, K2, 1000),
}

st.set_page_config(
    page_title="Variational Dashboard",
    page_icon=LOGO_URL,
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    [data-testid="stSidebar"], [data-testid="collapsedControl"],
    [data-testid="stSidebarCollapsedControl"] {display: none;}
    .block-container {padding-top: 3.5rem;}
    .app-header {display: flex; align-items: center; gap: 16px; margin-bottom: 0.5rem;}
    .app-header img {width: 64px; height: 64px; object-fit: contain; border-radius: 12px; flex-shrink: 0;}
    .app-header h1 {margin: 0; padding: 0; line-height: 1.25;}
    .link-row a {text-decoration: none;}
    .link-row img {height: 18px; width: 18px; vertical-align: middle; margin-right: 6px;}
    </style>
    """,
    unsafe_allow_html=True,
)

CHART_TITLE_SIZE = 20
_plotly_chart = st.plotly_chart


def _plotly_chart_big_title(fig, *args, **kwargs):
    fig.update_layout(
        title=dict(x=0, xref="container", xanchor="left", y=1, yref="container", yanchor="top",
                   pad=dict(l=8, t=18)),
        title_font=dict(size=CHART_TITLE_SIZE),
        margin=dict(t=125),
    )
    if not any(getattr(t, "type", None) == "pie" for t in fig.data):
        # every legend sits at the top, centred
        fig.update_layout(legend=dict(orientation="h", x=0.5, xanchor="center", y=1.02, yanchor="bottom",
                                      title_text=""))
    fig.update_traces(automargin=True, selector=dict(type="pie"))
    return _plotly_chart(fig, *args, **kwargs)


st.plotly_chart = _plotly_chart_big_title


def _svg_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


WEBSITE_ICON = _svg_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#1a1a1a" '
    'stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/>'
    '<ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></svg>'
)
X_ICON = _svg_uri(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="#1a1a1a"><path d="M18.244 2.25h3.308'
    'l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 '
    '17.52h1.833L7.084 4.126H5.117z"/></svg>'
)


# ─────────────────────────────── Helpers ──────────────────────────────
def fmt_usd(n, decimals=2):
    if n is None or pd.isna(n):
        return "—"
    a = abs(n)
    sign = "-" if n < 0 else ""
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"{sign}${a / div:,.{decimals}f}{suf}"
    return f"{sign}${a:,.{decimals}f}"


def fmt_int(n):
    return "—" if n is None or pd.isna(n) else f"{n:,.0f}"


def pchg(cur, prev):
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev) or prev == 0:
        return None
    return (cur / prev - 1) * 100


def short_addr(a):
    return f"{a[:6]}…{a[-4:]}" if isinstance(a, str) and len(a) > 12 else a


LINK_RE = re.compile(r"charts/([0-9a-f-]{36})/data\?[^\s]*?v=(\d+)&key=([A-Za-z0-9]+)")


def parse_links(text: str) -> dict:
    """Map endpoint name -> (v, key) from pasted API links (chart id decides the endpoint)."""
    by_id = {cid: name for name, (cid, *_rest) in ENDPOINTS.items()}
    out = {}
    bare = (text or "").strip()
    if re.fullmatch(r"[A-Za-z0-9]{16,40}", bare):  # a lone key: use it for every endpoint, keep default v
        return {name: (None, bare) for name in ENDPOINTS}
    for cid, v, k in LINK_RE.findall(text or ""):
        if cid in by_id:
            out[by_id[cid]] = (int(v), k)
    return out


KEY_PAGE = "https://variational.entropyadvisors.com/chart/420c72df-47e0-4e7a-8e76-79db51149c81/settlement-pool-ranking"
KEY_RE = re.compile(r"api\.entropydata\.co/public/sites/[^\s\"']*?v=(\d+)&key=([A-Za-z0-9]+)")


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def discover_links():
    """Open the public chart page in a headless browser (like pressing F12 > Network) and read the
    current `key` / `v` from the API request the page itself makes. Returns (links, message)."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # noqa: BLE001
        return {}, "playwright is not installed (pip install playwright && playwright install chromium)"
    found = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(user_agent=UA)
            page = ctx.new_page()
            page.on("request", lambda r: found.append(r.url) if "api.entropydata.co" in r.url else None)
            page.goto(KEY_PAGE, wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(3000)
            browser.close()
    except Exception as e:  # noqa: BLE001
        return {}, f"browser discovery failed: {e}"
    keys = [(int(v), k) for u in found for v, k in KEY_RE.findall(u)]
    if not keys:
        return {}, "no api.entropydata.co request with a key was seen on the page"
    v, k = keys[-1]
    links = {name: (None, k) for name in ENDPOINTS}      # one key works for every endpoint
    links.update(parse_links("\n".join(found)))          # exact v/key for any chart the page loaded
    return links, f"key discovered automatically ({k[:4]}…)"


def current_links() -> dict:
    """Fresh v/key pairs: api_links.txt next to the app, overridden by links pasted in the page."""
    out = {}
    if AUTO_DISCOVER:
        out.update(discover_links()[0])
    f = Path("api_links.txt")
    if f.exists():
        out.update(parse_links(f.read_text(encoding="utf-8")))
    out.update(st.session_state.get("links", {}))
    return out


def api_url(key):
    cid, v, k, limit = ENDPOINTS[key]
    if key in current_links():
        nv, k = current_links()[key]
        v = nv or v
    return f"{BASE}/{cid}/data?limit={limit}&offset=0&v={v}&key={k}"


SITE = "https://variational.entropyadvisors.com/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")
# The API answers 403 to bare scripts; it expects requests that look like they come from the embedded site.
HEADER_SETS = [
    {"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Referer": SITE, "Origin": SITE.rstrip("/"),
     "Accept-Language": "en-US,en;q=0.9", "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors",
     "Sec-Fetch-Site": "cross-site"},
    {"User-Agent": UA, "Accept": "*/*", "Referer": SITE},
    {"User-Agent": UA, "Accept": "*/*"},
]
# Default (Streamlit Cloud): read data/*.json, refreshed daily by the GitHub Action (update_data.py).
# Set env VARIATIONAL_LIVE=1 to fetch live from the API instead (needs playwright for the key lookup).
LIVE_MODE = os.environ.get("VARIATIONAL_LIVE") == "1"
AUTO_DISCOVER = LIVE_MODE
LOCAL_DIR = Path("data")  # optional fallback: data/<name>.json (the raw API response saved from the browser)


def _to_df(j) -> pd.DataFrame:
    return pd.DataFrame(j["rows"], columns=[c["name"] for c in j["columns"]])


@st.cache_data(ttl=900, show_spinner=False)
def fetch_table(url: str, name: str) -> pd.DataFrame:
    f = LOCAL_DIR / f"{name}.json"
    if not LIVE_MODE and f.exists():
        return _to_df(json.loads(f.read_text(encoding="utf-8")))
    last_err = None
    try:  # browser-like TLS fingerprint (pip install curl_cffi) - often needed when a CDN blocks python-requests
        from curl_cffi import requests as cffi_requests
        r = cffi_requests.get(url, headers={"Referer": SITE, "Origin": SITE.rstrip("/")},
                              impersonate="chrome", timeout=60)
        r.raise_for_status()
        return _to_df(r.json())
    except Exception as e:  # noqa: BLE001
        last_err = e
    for h in HEADER_SETS:
        try:
            r = requests.get(url, headers=h, timeout=60)
            r.raise_for_status()
            return _to_df(r.json())
        except Exception as e:  # noqa: BLE001
            last_err = e
    f = LOCAL_DIR / f"{name}.json"
    if f.exists():
        return _to_df(json.loads(f.read_text(encoding="utf-8")))
    raise last_err


LOAD_ERRORS = {}


def load(key):
    up = st.session_state.get("uploads", {}).get(key)
    if up is not None:
        return _to_df(up)
    try:
        return fetch_table(api_url(key), key)
    except Exception as e:  # noqa: BLE001
        LOAD_ERRORS[key] = str(e)
        return pd.DataFrame()


def to_date(df, col="date"):
    if df.empty:
        return df
    df = df.copy()
    df[col] = pd.to_datetime(df[col])
    return df.sort_values(col).reset_index(drop=True)


# ─────────────────────────────── Load data ────────────────────────────
with st.spinner("Fetching Variational data..."):
    raw = {k: load(k) for k in ENDPOINTS}

if any(v.empty for v in raw.values()):
    with st.expander("⚠️ Some APIs could not be fetched (HTTP 403 / network) — upload the JSON files manually",
                     expanded=all(v.empty for v in raw.values())):
        for k, e in LOAD_ERRORS.items():
            st.caption(f"{k}: {e}")
        if AUTO_DISCOVER:
            st.caption(f"Automatic key lookup: {discover_links()[1]}")
        st.write("**Keys rotate:** the `key=` and `v=` values in the API links change over time, so old links return 403. "
                 "Paste the current links from the website here (one per line) and the dashboard will use them.")
        pasted = st.text_area("Fresh API links (or just today's key)", height=120, placeholder="https://api.entropydata.co/public/sites/...")
        if st.button("Use these links"):
            new_links = parse_links(pasted)
            if new_links:
                st.session_state["links"] = {**st.session_state.get("links", {}), **new_links}
                st.cache_data.clear()
                st.rerun()
            else:
                st.warning("No valid Variational API links found.")
        st.write("Open each API link in your browser, save the JSON, and upload all files here "
                 "(file names do not matter: each file is matched by its columns).")
        files = st.file_uploader("Upload API JSON files", type=["json", "txt"], accept_multiple_files=True)
        SIGS = {"volume_oi": "volume_crypto_majors", "long_short": "total_long_oi", "slippage": "slippage_bps",
                "tradfi_vol": "tradfi_volume", "tradfi_oi": "tradfi_taker_oi", "tvl": "settlement_pool_tvl_usd",
                "accounts": "grain", "flows": "new_user_flow_usd", "pool_states": "live_pools",
                "top_pools": "wallet_address"}
        if files:
            ups = {}
            for fl in files:
                try:
                    j = json.loads(fl.getvalue().decode("utf-8"))
                    names = {c["name"] for c in j["columns"]}
                    for k, sig in SIGS.items():
                        if sig in names:
                            ups[k] = j
                except Exception:  # noqa: BLE001
                    st.warning(f"Could not read {fl.name}")
            if ups and ups.keys() != st.session_state.get("uploads", {}).keys():
                st.session_state["uploads"] = {**st.session_state.get("uploads", {}), **ups}
                st.rerun()

if all(v.empty for v in raw.values()):
    st.error("Could not load any of the Variational APIs. See the box above.")
    st.stop()

# 1 — volume & OI by category
d1 = to_date(raw["volume_oi"])
CATS = ["crypto_majors", "rwa", "other"]
CAT_NAMES = ["Crypto Majors", "TradFi / RWA", "Other"]
CAT_COLORS = [PRIMARY, "#f58518", "#54a24b"]
if not d1.empty:
    for c in [f"volume_{x}" for x in CATS] + [f"oi_{x}" for x in CATS] + ["oi_olp", "cumulative_volume"]:
        d1[c] = pd.to_numeric(d1[c], errors="coerce").fillna(0)
    d1["volume_total"] = d1[[f"volume_{x}" for x in CATS]].sum(axis=1)
    d1["oi_total"] = d1[[f"oi_{x}" for x in CATS]].sum(axis=1)
    d1["vol_7d_avg"] = d1["volume_total"].rolling(7, min_periods=1).mean()
    d1["vol_30d_avg"] = d1["volume_total"].rolling(30, min_periods=1).mean()
    d1["rwa_share"] = np.where(d1["volume_total"] > 0, d1["volume_rwa"] / d1["volume_total"] * 100, np.nan)
    d1["rwa_share_7d"] = d1["volume_rwa"].rolling(7, min_periods=1).sum() / d1["volume_total"].rolling(7, min_periods=1).sum() * 100
    d1["vol_oi_ratio"] = np.where(d1["oi_total"] > 0, d1["volume_total"] / d1["oi_total"], np.nan)

# 2 — long / short
d2 = to_date(raw["long_short"])
if not d2.empty:
    d2["net_long"] = d2["total_long_oi"] - d2["total_short_oi"]
    d2["long_share"] = d2["total_long_oi"] / (d2["total_long_oi"] + d2["total_short_oi"]) * 100
    d2["ratio_7d"] = d2["long_short_ratio"].rolling(7, min_periods=1).mean()

# 3 — slippage (long format)
d3 = to_date(raw["slippage"])
TICKERS = sorted(d3["ticker"].unique().tolist()) if not d3.empty else []

# 4 / 5 — TradFi
d4 = to_date(raw["tradfi_vol"])
d4p = pd.DataFrame()
if not d4.empty:
    d4p = d4.pivot_table(index="date", columns="instrument_type",
                         values=["tradfi_volume", "tradfi_gross_oi"], aggfunc="sum").fillna(0)
    d4p.columns = [f"{a}_{b}" for a, b in d4p.columns]
    for c in ["tradfi_volume_perp", "tradfi_volume_swap", "tradfi_gross_oi_perp", "tradfi_gross_oi_swap"]:
        if c not in d4p.columns:
            d4p[c] = 0.0
    d4p = d4p.reset_index()
    d4p["volume_total"] = d4p["tradfi_volume_perp"] + d4p["tradfi_volume_swap"]
    d4p["oi_total"] = d4p["tradfi_gross_oi_perp"] + d4p["tradfi_gross_oi_swap"]
    d4p["swap_share"] = np.where(d4p["volume_total"] > 0, d4p["tradfi_volume_swap"] / d4p["volume_total"] * 100, np.nan)
    d4p["cum_swap_volume"] = d4p["tradfi_volume_swap"].cumsum()
    d4p["cum_perp_volume"] = d4p["tradfi_volume_perp"].cumsum()
d5 = to_date(raw["tradfi_oi"])

# 6 — TVL
d6 = to_date(raw["tvl"])
TVL_COLS = ["settlement_pool_tvl_usd", "core_olp_vault_tvl_usd", "treasury_tvl_usd",
            "referral_reward_pool_tvl_usd", "olp_hedging_evm_tvl_usd"]
TVL_NAMES = ["Settlement Pool", "Core OLP Vault", "Treasury", "Referral Reward Pool", "OLP Hedging (EVM)"]
if not d6.empty:
    d6["tvl_sum_components"] = d6[TVL_COLS].sum(axis=1)

# 7 — accounts (multi grain)
d7 = raw["accounts"].copy()
if not d7.empty:
    d7["date"] = pd.to_datetime(d7["date"])
u_daily = d7[d7["grain"] == "daily"].sort_values("date").reset_index(drop=True) if not d7.empty else pd.DataFrame()
u_week = d7[d7["grain"] == "weekly"].sort_values("date").reset_index(drop=True) if not d7.empty else pd.DataFrame()
u_month = d7[d7["grain"] == "monthly"].sort_values("date").reset_index(drop=True) if not d7.empty else pd.DataFrame()
u_quarter = d7[d7["grain"] == "quarterly"].sort_values("date").reset_index(drop=True) if not d7.empty else pd.DataFrame()

# 8 — flows & activity
d8 = to_date(raw["flows"])
if not d8.empty:
    d8["net_flow"] = d8["new_user_flow_usd"] + d8["returning_user_flow_usd"]
    d8["cum_net_flow"] = d8["net_flow"].cumsum()
    d8["cum_new_flow"] = d8["new_user_flow_usd"].cumsum()
    d8["cum_returning_flow"] = d8["returning_user_flow_usd"].cumsum()
    d8["net_flow_30d"] = d8["net_flow"].rolling(30, min_periods=1).sum()
    d8["stickiness"] = np.where(d8["active_accounts_30d"] > 0, d8["daily_active_accounts"] / d8["active_accounts_30d"] * 100, np.nan)
    d8["flow_per_new_account"] = np.where(d8["new_accounts"] > 0, d8["new_user_flow_usd"] / d8["new_accounts"], np.nan)
    d8["dau_7d_avg"] = d8["daily_active_accounts"].rolling(7, min_periods=1).mean()

# 9 — pool lifecycle
d9 = to_date(raw["pool_states"])
if not d9.empty:
    d9["total_pools"] = d9[["live_pools", "dormant_pools", "unactivated_pools"]].sum(axis=1)
    d9["activated_pools"] = d9["live_pools"] + d9["dormant_pools"]
    d9["live_ratio"] = np.where(d9["activated_pools"] > 0, d9["live_pools"] / d9["activated_pools"] * 100, np.nan)
    d9["activation_rate"] = np.where(d9["total_pools"] > 0, d9["activated_pools"] / d9["total_pools"] * 100, np.nan)

# 10 — top pools snapshot
d10 = raw["top_pools"].copy()
TOTAL_POOL_BALANCE = None
if not d10.empty:
    d10 = d10.sort_values("rank").reset_index(drop=True)
    if len(d10) < 100:
        st.warning(f"Top-pools data holds only {len(d10)} pools (truncated). Re-run the 'Update data' GitHub Action "
                   "with the fixed update_data.py, or restore data/top_pools.json (1000 rows).")
    if d10["pct_of_total"].iloc[0] and d10["pct_of_total"].iloc[0] > 0:
        TOTAL_POOL_BALANCE = d10["balance_usd"].iloc[0] / (d10["pct_of_total"].iloc[0] / 100)
    d10["short"] = d10["wallet_address"].map(short_addr)
    d10["net_flow_usd"] = d10["lifetime_inflow_usd"] - d10["lifetime_outflow_usd"]
    d10["turnover_x"] = (d10["lifetime_inflow_usd"] + d10["lifetime_outflow_usd"]) / d10["balance_usd"]
    d10["cum_share"] = d10["balance_usd"].cumsum() / TOTAL_POOL_BALANCE * 100 if TOTAL_POOL_BALANCE else np.nan

# ─────────────────────────────── Header ───────────────────────────────
st.markdown(
    f"""
    <div class="app-header">
        <img src="{LOGO_URL}" alt="Variational logo">
        <h1>Variational — Platform Activity Dashboard</h1>
    </div>
    """,
    unsafe_allow_html=True,
)
st.markdown(
    """
    <div style="margin-top: 4px; margin-bottom: 14px; font-size: 16px;">
        <div style="display: flex; align-items: center; gap: 10px;">
            <img src="https://pbs.twimg.com/profile_images/2060406047391559681/sA9zPNKM_400x400.jpg" style="width:25px; height:25px; border-radius: 50%;">
            <span>Built by: <a href="https://x.com/0xeman_raz" target="_blank">Eman Raz</a></span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

all_dates = [x["date"] for x in (d1, d2, d3, d4p, d5, d6, u_daily, d8, d9) if not x.empty]
DATA_MIN = min(x.min() for x in all_dates)
DATA_MAX = max(x.max() for x in all_dates)

ABOUT_COLOR = PRIMARY
st.markdown(
    f"""
    <div style="background:linear-gradient(180deg,#f3f8fe 0%,#dcebfd 100%); border:1.5px solid {ABOUT_COLOR};
                border-left:6px solid {ABOUT_COLOR}; border-radius:12px; padding:14px 18px; margin:6px 0 14px 0;
                color:#1a1a1a; font-size:16px; line-height:1.6;">
        This dashboard tracks <b>Variational</b>, a perpetual-futures DEX with an <b>Omni Liquidity Pool (OLP)</b>
        as counterparty: trading volume and open interest by market category (crypto majors, TradFi/RWA, other),
        long/short positioning, slippage, TradFi perp &amp; swap markets, TVL by component, user and account growth,
        capital flows from new vs returning users, settlement-pool lifecycle and the largest pools by balance.
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""
    <div class="link-row">
        <a href="{WEBSITE_URL}" target="_blank"><img src="{WEBSITE_ICON}" alt="">Variational Website</a>
        &nbsp;&nbsp;|&nbsp;&nbsp;
        <a href="{X_URL}" target="_blank"><img src="{X_ICON}" alt="">Variational X Account</a>
    </div>
    """,
    unsafe_allow_html=True,
)

# ─────────────────────────────── KPIs ─────────────────────────────────
CARD_COLOR = PRIMARY
NEUTRAL_SUB = "#1f4e8c"
POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"


def kpi_card(col, label: str, value: str, sub: str = None, sub_color: str = NEUTRAL_SUB,
             value_size: int = 28, height: int = 140):
    sub_html = (f'<div style="font-size:14px; font-weight:700; color:{sub_color}; margin-top:2px;">{sub}</div>'
                if sub else '<div style="font-size:14px; margin-top:2px;">&nbsp;</div>')
    col.markdown(
        f"""
<div style="background:linear-gradient(180deg,#f3f8fe 0%,#cfe3fc 100%); border:1.5px solid {CARD_COLOR};
            border-left:6px solid {CARD_COLOR}; border-radius:14px; padding:14px 16px; margin-bottom:14px;
            box-shadow:0 2px 8px rgba(72,152,245,0.35); height:{height}px; box-sizing:border-box;">
  <div style="font-size:14px; font-weight:700; color:{NEUTRAL_SUB};">{label}</div>
  <div style="font-size:{value_size}px; font-weight:800; color:#1a1a1a; line-height:1.25; word-break:break-word;">{value}</div>
  {sub_html}
</div>
""",
        unsafe_allow_html=True,
    )


def change_sub(chg, label: str):
    if chg is None or pd.isna(chg):
        return "N/A", "#6b7280"
    arrow = "▲" if chg > 0 else "▼" if chg < 0 else "●"
    color = POS_COLOR if chg > 0 else NEG_COLOR if chg < 0 else "#6b7280"
    return f"{arrow} {chg:+.2f}% vs {label}", color


def last(df, col, n=1):
    return df[col].iloc[-n] if (not df.empty and len(df) >= n) else None


def win_sum(df, col, n, offset=0):
    if df.empty or len(df) < n + offset:
        return None
    s = df[col].iloc[len(df) - n - offset: len(df) - offset]
    return s.sum()


# Row 1 — volume
r1 = st.columns(4)
v_last, v_prev = last(d1, "volume_total"), last(d1, "volume_total", 2)
txt, clr = change_sub(pchg(v_last, v_prev), "previous day")
kpi_card(r1[0], "Trading Volume (24h)", fmt_usd(v_last), txt, clr)
v7, v7p = win_sum(d1, "volume_total", 7), win_sum(d1, "volume_total", 7, 7)
txt, clr = change_sub(pchg(v7, v7p), "previous 7d")
kpi_card(r1[1], "Trading Volume (7d)", fmt_usd(v7), txt, clr)
v30, v30p = win_sum(d1, "volume_total", 30), win_sum(d1, "volume_total", 30, 30)
txt, clr = change_sub(pchg(v30, v30p), "previous 30d")
kpi_card(r1[2], "Trading Volume (30d)", fmt_usd(v30), txt, clr)
kpi_card(r1[3], "Cumulative Volume", fmt_usd(last(d1, "cumulative_volume")),
         f"Avg daily (30d): {fmt_usd(last(d1, 'vol_30d_avg'))}")

# Row 2 — OI / positioning / TVL / slippage
r2 = st.columns(4)
oi_last, oi_prev = last(d1, "oi_total"), last(d1, "oi_total", 2)
txt, clr = change_sub(pchg(oi_last, oi_prev), "previous day")
kpi_card(r2[0], "Open Interest", fmt_usd(oi_last), txt, clr)
ls_last = last(d2, "long_short_ratio")
kpi_card(r2[1], "Long / Short Ratio", f"{ls_last:.2f}" if ls_last is not None else "—",
         f"Long {last(d2, 'long_share'):.1f}% · Short {100 - last(d2, 'long_share'):.1f}%" if ls_last is not None else None)
tvl_last, tvl_7 = last(d6, "total_tvl_usd"), last(d6, "total_tvl_usd", 8)
txt, clr = change_sub(pchg(tvl_last, tvl_7), "7d ago")
kpi_card(r2[2], "Total Value Locked", fmt_usd(tvl_last), txt, clr)
if not d3.empty:
    sl_last = d3[d3["date"] == d3["date"].max()].set_index("ticker")["slippage_bps"]
    kpi_card(r2[3], "BTC Slippage (bps)", f"{sl_last.get('BTC', np.nan):.2f}",
             " · ".join(f"{t} {sl_last[t]:.2f}" for t in ("ETH", "SOL", "HYPE") if t in sl_last.index))
else:
    kpi_card(r2[3], "BTC Slippage (bps)", "—")

# Row 3 — users / pools / flows
r3 = st.columns(4)
kpi_card(r3[0], "Total Accounts", fmt_int(last(u_daily, "cumulative_accounts")),
         f"New today: {fmt_int(last(u_daily, 'new_accounts'))}")
kpi_card(r3[1], "Daily Active Accounts", fmt_int(last(d8, "daily_active_accounts")),
         f"7d avg: {fmt_int(last(d8, 'dau_7d_avg'))} · 30d unique: {fmt_int(last(d8, 'active_accounts_30d'))}")
kpi_card(r3[2], "Live Pools", fmt_int(last(d9, "live_pools")),
         f"Dormant {fmt_int(last(d9, 'dormant_pools'))} · Unactivated {fmt_int(last(d9, 'unactivated_pools'))}")
nf30 = win_sum(d8, "net_flow", 30)
kpi_card(r3[3], "Net USD Flow (30d)", fmt_usd(nf30), "Into settlement pools",
         POS_COLOR if (nf30 or 0) >= 0 else NEG_COLOR)

# Row 4 — TradFi / concentration
r4 = st.columns(4)
kpi_card(r4[0], "TradFi/RWA Volume Share (30d)",
         f"{(win_sum(d1, 'volume_rwa', 30) / v30 * 100):.1f}%" if v30 else "—",
         f"RWA volume 30d: {fmt_usd(win_sum(d1, 'volume_rwa', 30))}")
kpi_card(r4[1], "TradFi/RWA Open Interest", fmt_usd(last(d1, "oi_rwa")),
         f"Share of OI: {last(d1, 'oi_rwa') / oi_last * 100:.1f}%" if oi_last else None)
if TOTAL_POOL_BALANCE:
    top10 = d10["balance_usd"].head(10).sum() / TOTAL_POOL_BALANCE * 100
    kpi_card(r4[2], "Top-10 Pools Share", f"{top10:.1f}%", f"Top-1 pool: {d10['pct_of_total'].iloc[0]:.2f}% of balances")
else:
    kpi_card(r4[2], "Top-10 Pools Share", "—")
kpi_card(r4[3], "Total Settlement Pools", fmt_int(last(d9, "total_pools")),
         f"Activation rate: {last(d9, 'activation_rate'):.1f}%" if not d9.empty else None)

st.divider()

# ─────────────────────────── Date range filter ────────────────────────
PRESETS = {"30D": 30, "90D": 90, "180D": 180, "1Y": 365, "All": None}
c_a, c_b = st.columns([3, 2])
with c_a:
    preset = st.radio("Date range for charts (KPIs above always show the latest data)",
                      list(PRESETS), index=len(PRESETS) - 1, horizontal=True)
with c_b:
    if st.button("🔄 Refresh data"):
        st.cache_data.clear()
        st.rerun()
START = DATA_MIN if PRESETS[preset] is None else max(DATA_MIN, DATA_MAX - pd.Timedelta(days=PRESETS[preset] - 1))
END = DATA_MAX
st.caption(f"Showing {START:%Y-%m-%d} → {END:%Y-%m-%d}. Trading data (volume, OI, long/short, slippage, TradFi) starts "
           f"{d1['date'].min():%Y-%m-%d}; TVL, accounts, flows and pools start {d6['date'].min() if not d6.empty else DATA_MIN:%Y-%m-%d}."
           if not d1.empty else f"Showing {START:%Y-%m-%d} → {END:%Y-%m-%d}.")


def rng(df, col="date"):
    return df if df.empty else df[(df[col] >= START) & (df[col] <= END)]


f1, f2, f3, f4, f5, f6 = rng(d1), rng(d2), rng(d3), rng(d4p), rng(d5), rng(d6)
fu, f8, f9 = rng(u_daily), rng(d8), rng(d9)


# ─────────────────────────── Chart helpers ────────────────────────────
def show(fig, height=430):
    fig.update_layout(height=height)
    st.plotly_chart(fig, use_container_width=True)


def lines(df, cols, names, title, ytitle="", colors=None, log=False, hline=None, x="date"):
    m = df[[x] + cols].melt(id_vars=x, var_name="series", value_name="value")
    m["series"] = m["series"].map(dict(zip(cols, names)))
    cmap = dict(zip(names, colors or PALETTE))
    fig = px.line(m, x=x, y="value", color="series", color_discrete_map=cmap, title=title, log_y=log)
    fig.update_layout(xaxis_title=None, yaxis_title=ytitle, showlegend=len(cols) > 1,
                      legend=dict(orientation="h", y=-0.2, title=None))
    if hline is not None:
        fig.add_hline(y=hline, line_dash="dash", line_color="gray")
    return fig


def stack(df, cols, names, title, kind="bar", norm=False, colors=None, ytitle="", x="date"):
    m = df[[x] + cols].melt(id_vars=x, var_name="series", value_name="value")
    m["series"] = m["series"].map(dict(zip(cols, names)))
    cmap = dict(zip(names, colors or PALETTE))
    if kind == "bar":
        fig = px.bar(m, x=x, y="value", color="series", color_discrete_map=cmap, title=title,
                     category_orders={"series": names})
        fig.update_layout(barmode="stack")
        if norm:
            fig.update_layout(barnorm="percent")
    else:
        fig = px.area(m, x=x, y="value", color="series", color_discrete_map=cmap, title=title,
                      groupnorm="percent" if norm else None, category_orders={"series": names})
    fig.update_layout(xaxis_title=None, legend=dict(orientation="h", y=-0.2, title=None),
                      yaxis_title="Share (%)" if norm else ytitle)
    if norm:
        fig.update_layout(yaxis_ticksuffix="%")
    return fig


def T(title, sub=None):
    """Chart title with an optional faded footnote line underneath."""
    if not sub:
        return title
    return f'{title}<br><span style="font-size:13px;font-weight:400;color:#8a94a6">{sub}</span>'


def area1(df, col, name, title, ytitle="", color=PRIMARY, x="date"):
    fig = px.area(df, x=x, y=col, title=title, color_discrete_sequence=[color])
    fig.update_layout(xaxis_title=None, yaxis_title=ytitle, showlegend=False)
    return fig


def bars(df, x, y, title, ytitle="", color=PRIMARY, text=None, pn=False, fmt=None, bar_colors=None, label_idx=None):
    """fmt: function turning a value into the label written on top of the bar.
    bar_colors: one colour per bar. label_idx: positions that get a label (default: all)."""
    d = df.copy()
    if pn:
        d["_dir"] = np.where(d[y] >= 0, "Positive", "Negative")
        fig = px.bar(d, x=x, y=y, color="_dir", color_discrete_map={"Positive": GREEN, "Negative": RED}, title=title)
        fig.update_layout(showlegend=False)
    else:
        fig = px.bar(d, x=x, y=y, title=title, color_discrete_sequence=[color], text=text)
    fig.update_layout(xaxis_title=None, yaxis_title=ytitle)
    if bar_colors is not None:
        fig.update_traces(marker_color=list(bar_colors))
    if fmt is not None:
        idx = set(range(len(d))) if label_idx is None else set(label_idx)
        labels = [fmt(v) if i in idx else "" for i, v in enumerate(d[y])]
        fig.update_traces(text=labels, textposition="outside", cliponaxis=False)
        top = float(np.nanmax(d[y].values)) if len(d) else 0
        if top > 0:
            fig.update_yaxes(range=[0, top * 1.18])
    return fig


BLUES = ["#1f4e8c", "#2f6fc4", "#4898f5", "#7ab6f8", "#a9d0fb", "#cfe3fc", "#e8f1fe"]


def exploded_pie(s, title, colors=None, height=430, pull=0.08):
    """Exploded pie: names and percentages live in the legend, so tiny slices never need outside labels."""
    s = s[s > 0]
    total = s.sum()

    def _pct(v):
        p = v / total * 100
        return f"{p:.1f}%" if p >= 0.1 else "<0.1%"

    labels = [f"{n} · {_pct(v)}" for n, v in s.items()]
    cols = [(colors or BLUES)[i % len(colors or BLUES)] for i in range(len(s))]
    fig = go.Figure(go.Pie(
        labels=labels, values=s.values, pull=[pull] * len(s), marker=dict(colors=cols, line=dict(color="white", width=1)),
        sort=False, direction="clockwise", textinfo="percent", textposition="inside",
        insidetextorientation="horizontal",
        hovertemplate="%{label}<br>%{value:,.0f}<extra></extra>",
    ))
    fig.update_layout(
        title=title, height=height, showlegend=True,
        legend=dict(orientation="v", x=1.02, xanchor="left", y=0.5, yanchor="middle"),
        uniformtext=dict(minsize=11, mode="hide"),
        margin=dict(l=20, r=20, t=60, b=20),
    )
    return fig


def pie(s, title, colors=None, hole=0.5, height=430):
    s = s[s > 0]
    fig = px.pie(names=s.index, values=s.values, hole=hole, title=title,
                 color=s.index, color_discrete_map=colors or {}, color_discrete_sequence=PALETTE)
    fig.update_traces(textposition="inside", textinfo="percent+label")
    fig.update_layout(showlegend=False, height=height)
    return fig


def monthly(df, cols, how="sum", x="date"):
    g = df.set_index(x)[cols].resample("MS")
    m = (g.sum() if how == "sum" else g.mean() if how == "mean" else g.last()).reset_index()
    m["month"] = m[x].dt.strftime("%Y-%m")
    return m


def need(df, name="data"):
    if df.empty:
        st.info(f"No {name} available.")
        return False
    return True


def section(title, desc=None):
    """Section heading as a full-width card in the KPI style, with a short description underneath."""
    if not desc:
        st.header(title)
        return
    st.markdown(
        f"""
<div style="background:linear-gradient(180deg,#f3f8fe 0%,#cfe3fc 100%); border:1.5px solid {CARD_COLOR};
            border-left:6px solid {CARD_COLOR}; border-radius:14px; padding:14px 18px; margin:6px 0 16px 0;
            box-shadow:0 2px 8px rgba(72,152,245,0.35); box-sizing:border-box;">
  <div style="font-size:28px; font-weight:800; color:#1a1a1a; line-height:1.25;">{title}</div>
  <div style="font-size:15px; font-weight:600; color:{NEUTRAL_SUB}; margin-top:4px; line-height:1.5;">{desc}</div>
</div>
""",
        unsafe_allow_html=True,
    )


def note_box(text):
    st.markdown(
        f"""
<div style="background:linear-gradient(180deg,#f3f8fe 0%,#dcebfd 100%); border:1.5px solid {CARD_COLOR};
            border-left:6px solid {CARD_COLOR}; border-radius:12px; padding:12px 16px; margin:8px 0 6px 0;
            color:#1a1a1a; font-size:15px; line-height:1.6;">{text}</div>
""",
        unsafe_allow_html=True,
    )


DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# ═════════════════════════ Platform Overview ═════════════════════════
section("Variational Overview", "A one-glance view of the platform: how much is traded, how much risk is open, how much capital is locked and how many people are active.")
c1, c2 = st.columns(2)
with c1:
    if need(f1, "volume data"):
        show(lines(f1, ["vol_7d_avg"], ["7d avg"], T("Daily Trading Volume: 7 Day Average", "Each point is the average daily volume of the last 7 days.<br>"
                                                  "It smooths day-to-day swings (e.g. quiet weekends) to show the trend more clearly than raw daily volume."), "USD", [PRIMARY]))
with c2:
    if need(f1, "open interest data"):
        show(lines(f1, ["oi_total"], ["OI"], "Total Open Interest Over Time", "USD", [PRIMARY]))
c1, c2 = st.columns(2)
with c1:
    if need(f6, "TVL data"):
        show(lines(f6, ["total_tvl_usd"], ["TVL"], "Total Value Locked", "USD", [PRIMARY]))
with c2:
    if need(fu, "account data"):
        show(lines(fu, ["daily_active_accounts"], ["DAU"], "Daily Active Accounts", "Accounts", [PRIMARY]))

st.divider()

# ═════════════════════════ Trading Volume ════════════════════════════
section("Trading Volume", "How much notional value traders move each day, which markets drive it (crypto majors, TradFi/RWA, other) and how the pace changes over time.")
if need(f1, "volume data"):
    vcols = [f"volume_{x}" for x in CATS]
    c1, c2 = st.columns(2)
    with c1:
        show(stack(f1, vcols, CAT_NAMES, "Daily Volume by Market Category", colors=CAT_COLORS, ytitle="Volume (USD)"))
    with c2:
        show(stack(f1, vcols, CAT_NAMES, "Normalized Daily Volume by Category", norm=True, colors=CAT_COLORS))
    c1, c2 = st.columns(2)
    with c1:
        m = monthly(f1, vcols)
        show(stack(m, vcols, CAT_NAMES, T("Monthly Volume by Category", "*Current month is partial"), colors=CAT_COLORS,
                   ytitle="Volume (USD)", x="month"))
    with c2:
        s = f1[vcols].sum()
        s.index = CAT_NAMES
        show(pie(s, T("Volume Share by Category", "Selected range"), dict(zip(CAT_NAMES, CAT_COLORS))))
    c1, c2 = st.columns(2)
    with c1:
        show(lines(f1, ["volume_total", "vol_7d_avg", "vol_30d_avg"], ["Daily", "7d avg", "30d avg"],
                   "Total Volume: Daily vs Moving Average", "USD", [ "#b9d6fb", PRIMARY, "#f58518"]))
    with c2:
        show(area1(f1, "cumulative_volume", "Cumulative", "Cumulative Trading Volume Over Time", "USD"))
    c1, c2 = st.columns(2)
    with c1:
        w = f1.set_index("date")[vcols].resample("W-MON", label="left", closed="left").sum().reset_index()
        w["week"] = w["date"].dt.strftime("%Y-%m-%d")
        show(stack(w, vcols, CAT_NAMES, T("Weekly Volume by Category", "Week start"), colors=CAT_COLORS,
                   ytitle="Volume (USD)", x="week"))
    with c2:
        dw = f1.assign(dow=f1["date"].dt.dayofweek).groupby("dow")["volume_total"].mean().reindex(range(7))
        dw = pd.DataFrame({"day": DOW, "avg": dw.values})
        show(bars(dw, "day", "avg", "Average Daily Volume by Weekday", "USD", fmt=fmt_usd))
    c1, c2 = st.columns(2)
    with c1:
        show(lines(f1, ["rwa_share", "rwa_share_7d"], ["Daily", "7d rolling"],
                   "TradFi / RWA Share of Total Volume (%)", "%", ["#b9d6fb", PRIMARY]))
    with c2:
        show(lines(f1, ["vol_oi_ratio"], ["Volume / OI"], "Volume-to-Open-Interest Ratio (turnover)", "x", [PRIMARY]))

st.divider()

# ═════════════════════════ Open Interest ═════════════════════════════
section("Open Interest", "The total value of positions still open. It shows how much exposure traders hold and how that exposure is split across market categories.")
if need(f1, "open interest data"):
    ocols = [f"oi_{x}" for x in CATS]
    c1, c2 = st.columns(2)
    with c1:
        show(stack(f1, ocols, CAT_NAMES, "Open Interest by Category Over Time", kind="area", colors=CAT_COLORS, ytitle="USD"))
    with c2:
        show(stack(f1, ocols, CAT_NAMES, "Normalized Open Interest by Category Over Time", kind="area", norm=True, colors=CAT_COLORS))
    c1, c2 = st.columns(2)
    with c1:
        s = f1[ocols].iloc[-1]
        s.index = CAT_NAMES
        show(pie(s, "Latest Open Interest by Category", dict(zip(CAT_NAMES, CAT_COLORS))))
    with c2:
        m = monthly(f1, ocols, "mean")
        show(stack(m, ocols, CAT_NAMES, "Average Open Interest by Month", colors=CAT_COLORS, ytitle="USD", x="month"))
    c1, c2 = st.columns(2)
    with c1:
        show(lines(f1, ["oi_olp"], ["OLP OI"], "OLP Open Interest (counterparty side)", "USD", [PRIMARY]))
    with c2:
        d = f1.copy()
        d["oi_chg"] = d["oi_total"].diff()
        show(bars(d, "date", "oi_chg", "Daily Change in Open Interest", "USD", pn=True))

st.divider()

# ═════════════════════════ Long / Short ══════════════════════════════
section("Long / Short Positioning", "Whether traders are leaning bullish or bearish: open interest on the long vs short side, and how far the balance tilts.")
if need(f2, "long/short data"):
    c1, c2 = st.columns(2)
    with c1:
        show(lines(f2, ["total_long_oi", "total_short_oi"], ["Long OI", "Short OI"], "Long vs Short Open Interest Over Time",
                   "USD", [GREEN, RED]))
    with c2:
        show(lines(f2, ["long_short_ratio", "ratio_7d"], ["Daily", "7d avg"], "Long / Short Ratio Over Time", "Ratio",
                   ["#b9d6fb", PRIMARY], hline=1.0))
    c1, c2 = st.columns(2)
    with c1:
        show(bars(f2, "date", "net_long", T("Net Long Position Over Time", "Long OI − Short OI"), "USD", pn=True))
    with c2:
        show(lines(f2, ["long_share"], ["Long share"], "Long Share of Total OI Over Time (%)", "%", [PRIMARY], hline=50))
    c1, c2 = st.columns(2)
    with c1:
        fig = px.histogram(f2, x="long_short_ratio", nbins=40, color_discrete_sequence=[PRIMARY],
                           title="Distribution of Long / Short Ratio")
        fig.update_layout(xaxis_title="Ratio", yaxis_title="Days")
        show(fig)
    with c2:
        mm = monthly(f2, ["long_short_ratio"], "mean")
        imax, imin = int(mm["long_short_ratio"].values.argmax()), int(mm["long_short_ratio"].values.argmin())
        cols_m = [PRIMARY] * len(mm)
        cols_m[imax], cols_m[imin] = "#1f4e8c", "#b9d6fb"      # max = dark blue, min = light blue
        show(bars(mm, "month", "long_short_ratio", "Average Long / Short Ratio by Month", "Ratio",
                  fmt=lambda v: f"{v:.2f}", bar_colors=cols_m, label_idx=[imax, imin]))

st.divider()

# ═════════════════════════════ Slippage ══════════════════════════════
section("Slippage", "The execution cost traders pay on large orders, in basis points, for BTC, ETH, SOL and HYPE. Lower means deeper liquidity.")
if need(f3, "slippage data"):
    sel = st.multiselect("Tickers", TICKERS, default=TICKERS)
    smooth = st.checkbox("Smooth with 7-day average", value=False)
    sd = f3[f3["ticker"].isin(sel)]
    if sd.empty:
        st.info("Select at least one ticker.")
    else:
        pv = sd.pivot_table(index="date", columns="ticker", values="slippage_bps")
        if smooth:
            pv = pv.rolling(7, min_periods=1).mean()
        tcol = {t: PALETTE[i % len(PALETTE)] for i, t in enumerate(TICKERS)}
        pvr = pv.reset_index()
        cols = list(pv.columns)
        c1, c2 = st.columns(2)
        with c1:
            show(lines(pvr, cols, cols, "Slippage by Ticker (bps)", "bps", [tcol[c] for c in cols]))
        with c2:
            show(lines(pvr, cols, cols, "Slippage by Ticker (bps, log scale)", "bps (log)", [tcol[c] for c in cols], log=True))
        c1, c2 = st.columns(2)
        with c1:
            hm = sd.assign(month=sd["date"].dt.strftime("%Y-%m")).pivot_table(
                index="ticker", columns="month", values="slippage_bps", aggfunc="mean")
            fig = px.imshow(hm, aspect="auto", color_continuous_scale="Blues", text_auto=".2f",
                            title="Average Monthly Slippage (bps)")
            fig.update_layout(coloraxis_showscale=False)
            show(fig)
        with c2:
            fig = px.box(sd, x="ticker", y="slippage_bps", color="ticker", color_discrete_map=tcol,
                         title="Slippage Distribution by Ticker (bps)", log_y=True)
            fig.update_layout(showlegend=False, xaxis_title=None, yaxis_title="bps (log)")
            show(fig)
        st.subheader("Slippage Summary")
        stats = sd.groupby("ticker")["slippage_bps"].agg(
            Mean="mean", Median="median", P95=lambda s: s.quantile(0.95), Min="min", Max="max").reset_index()
        stats["Latest"] = stats["ticker"].map(sd[sd["date"] == sd["date"].max()].set_index("ticker")["slippage_bps"])
        st.dataframe(stats.rename(columns={"ticker": "Ticker"}), use_container_width=True, hide_index=True,
                     column_config={c: st.column_config.NumberColumn(format="%.3f")
                                    for c in ["Mean", "Median", "P95", "Min", "Max", "Latest"]})
    st.caption("Slippage is expressed in basis points (1 bps = 0.01%). Lower means a cheaper execution for traders.")

st.divider()

# ═══════════════════════ TradFi / RWA Markets ════════════════════════
section("TradFi / RWA Markets", "Trading and open interest in real-world-asset markets, split between perpetual contracts and swaps, and how fast this segment is growing.")
if need(f4, "TradFi data"):
    c1, c2 = st.columns(2)
    with c1:
        show(stack(f4, ["tradfi_volume_perp", "tradfi_volume_swap"], ["Perp", "Swap"],
                   "TradFi Daily Volume: Perp vs Swap", colors=[PRIMARY, "#f58518"], ytitle="USD"))
    with c2:
        show(stack(f4, ["tradfi_gross_oi_perp", "tradfi_gross_oi_swap"], ["Perp", "Swap"],
                   "TradFi Gross Open Interest: Perp vs Swap", kind="area", colors=[PRIMARY, "#f58518"], ytitle="USD"))
    c1, c2 = st.columns(2)
    with c1:
        mt = monthly(f4, ["tradfi_volume_perp", "tradfi_volume_swap"])
        show(stack(mt, ["tradfi_volume_perp", "tradfi_volume_swap"], ["Perp", "Swap"], "Monthly TradFi Volume",
                   colors=[PRIMARY, "#f58518"], ytitle="USD", x="month"))
    with c2:
        show(lines(f4, ["cum_perp_volume", "cum_swap_volume"], ["Perp", "Swap"], "Cumulative TradFi Volume",
                   "USD", [PRIMARY, "#f58518"]))
    c1, c2 = st.columns(2)
    with c1:
        sw = f4[f4["date"] >= pd.Timestamp("2026-08-31")]
        if not sw.empty:
            d = sw.assign(dow=sw["date"].dt.dayofweek).groupby("dow")["tradfi_volume_swap"].mean().reindex(range(7))
            show(bars(pd.DataFrame({"day": DOW, "avg": d.values}), "day", "avg",
                      "Average Swap Volume by Weekday (Since Launch)", "USD", fmt=fmt_usd))
    with c2:
        show(stack(f4, ["tradfi_volume_perp", "tradfi_volume_swap"], ["Perp", "Swap"],
                   "Normalized Daily TradFi Volume: Perp vs Swap", kind="area", norm=True,
                   colors=[PRIMARY, "#f58518"]))
    st.caption("Swap rows start on 2026-08-31 and show zero volume on market-closed days (typically Saturdays).")

st.divider()

# ═════════════════════════════ TVL ═══════════════════════════════════
section("Total Value Locked (TVL)", "The USD value of capital held in Variational contracts, its components, its peaks and drawdowns, and how efficiently it is used.")
if need(f6, "TVL data"):
    tcol_map = dict(zip(TVL_NAMES, [PRIMARY, "#f58518", "#54a24b", "#b279a2", "#72b7b2"]))

    # ---- six TVL KPIs (computed on the full history, like the KPIs at the top)
    tv = d6.set_index("date")["total_tvl_usd"].astype(float)
    cur_tvl = tv.iloc[-1]
    ath_val, ath_day = tv.max(), tv.idxmax()
    gap = ath_val - cur_tvl
    gap_pct = (cur_tvl / ath_val - 1) * 100
    dd = tv / tv.cummax() - 1
    trough_day = dd.idxmin()
    peak_day = tv.loc[:trough_day].idxmax()
    mdd = dd.min() * 100
    best_len, best_end, run = 0, None, 0
    for dt, up in (tv.diff() > 0).items():
        run = run + 1 if up else 0
        if run > best_len:
            best_len, best_end = run, dt
    streak_start = tv.index[tv.index.get_loc(best_end) - best_len + 1] if best_end is not None else None
    tail30 = tv.iloc[-30:]
    cv30 = tail30.std() / tail30.mean() * 100 if tail30.mean() else np.nan
    g_now = pchg(tv.iloc[-1], tv.iloc[-8]) if len(tv) >= 8 else None
    g_prev = pchg(tv.iloc[-8], tv.iloc[-15]) if len(tv) >= 15 else None
    mom = (g_now - g_prev) if (g_now is not None and g_prev is not None) else None

    k = st.columns(6)
    kpi_card(k[0], "TVL All-Time High", fmt_usd(ath_val), f"Reached on {ath_day:%Y-%m-%d}", value_size=22, height=150)
    kpi_card(k[1], "Distance from ATH", fmt_usd(gap),
             "At the all-time high" if gap <= 0 else f"▼ {gap_pct:.2f}% below ATH",
             POS_COLOR if gap <= 0 else NEG_COLOR, value_size=22, height=150)
    kpi_card(k[2], "Maximum Drawdown (MDD)", f"{mdd:.1f}%",
             f"{peak_day:%Y-%m-%d} → {trough_day:%Y-%m-%d}", value_size=22, height=150)
    kpi_card(k[3], "Consecutive Growth Days", f"{best_len} days",
             f"{streak_start:%Y-%m-%d} → {best_end:%Y-%m-%d}" if best_end is not None else None, value_size=22, height=150)
    kpi_card(k[4], "TVL Stability Index", f"{cv30:.1f}%" if pd.notna(cv30) else "—",
             "CV of TVL, last 30 days · lower = more stable", value_size=22, height=150)
    mtxt = f"{mom:+.2f} pp" if mom is not None else "—"
    msub = (f"7d growth {g_now:+.1f}% vs prior 7d {g_prev:+.1f}%" if mom is not None else None)
    kpi_card(k[5], "TVL Momentum", mtxt, msub,
             POS_COLOR if (mom or 0) >= 0 else NEG_COLOR, value_size=22, height=150)

    c1, c2 = st.columns(2)
    with c1:
        show(area1(f6, "total_tvl_usd", "TVL", "TVL Over Time", "USD"))
    with c2:
        show(lines(f6, ["total_tvl_usd"], ["TVL (log)"], "TVL Over Time (Log Scale)", "USD (log)", [PRIMARY], log=True))
    c1, c2 = st.columns(2)
    with c1:
        show(stack(f6, TVL_COLS, TVL_NAMES, "TVL by Component Over Time", kind="area", colors=list(tcol_map.values()), ytitle="USD"))
    with c2:
        show(stack(f6, TVL_COLS, TVL_NAMES, "Normalized TVL by Component Over Time", kind="area", norm=True,
                   colors=list(tcol_map.values())))
    c1, c2 = st.columns(2)
    with c1:
        s = f6[TVL_COLS].iloc[-1]
        s.index = TVL_NAMES
        show(pie(s, "Latest TVL Composition", tcol_map))
    with c2:
        mm = monthly(f6, ["total_tvl_usd"], "last")
        imax = int(mm["total_tvl_usd"].values.argmax())
        cols_m = [PRIMARY] * len(mm)
        cols_m[imax] = "#1f4e8c"
        show(bars(mm, "month", "total_tvl_usd", "Month-end TVL", "USD", fmt=fmt_usd, bar_colors=cols_m, label_idx=[imax]))
    c1, c2 = st.columns(2)
    with c1:
        d = f6.copy()
        d["tvl_chg"] = d["total_tvl_usd"].diff()
        show(bars(d, "date", "tvl_chg", "Daily TVL Change", "USD", pn=True))
    with c2:
        show(lines(f6, [TVL_COLS[1], TVL_COLS[2], TVL_COLS[3], TVL_COLS[4]], TVL_NAMES[1:],
                   "TVL: Smaller Components", "USD", list(tcol_map.values())[1:]))
    # cross-metrics
    if not d1.empty:
        x = d6.merge(d1[["date", "oi_total", "volume_total"]], on="date", how="inner")
        x = rng(x)
        if not x.empty:
            x["oi_tvl"] = x["oi_total"] / x["total_tvl_usd"]
            x["vol_tvl"] = x["volume_total"].rolling(7, min_periods=1).mean() / x["total_tvl_usd"]
            c1, c2 = st.columns(2)
            with c1:
                show(lines(x, ["oi_tvl"], ["OI / TVL"], T("Capital Utilisation Over Time", "Open interest ÷ TVL"), "x", [PRIMARY]))
            with c2:
                show(lines(x, ["vol_tvl"], ["Volume / TVL"], T("Capital Efficiency Over Time", "7d average daily volume ÷ TVL"), "x", [PRIMARY]))
    if not u_daily.empty:
        y = rng(d6.merge(u_daily[["date", "cumulative_accounts"]], on="date", how="inner"))
        if not y.empty:
            y["tvl_per_account"] = y["total_tvl_usd"] / y["cumulative_accounts"]
            fig = px.scatter(y, x="date", y="tvl_per_account", size="tvl_per_account", size_max=14,
                             color_discrete_sequence=[PRIMARY], title="TVL per Registered Account")
            fig.update_layout(xaxis_title=None, yaxis_title="USD", showlegend=False)
            show(fig)
    st.caption("`OLP Hedging (EVM)` has a one-day spike on 2026-06-04 (≈$1.3M vs ≈$15K on neighbouring days), "
               "which looks like a data artefact or a one-off event.")

st.divider()

# ═══════════════════════ Users & Accounts ════════════════════════════
section("Users & Accounts", "How many accounts exist, how many are new each day, how many are active, and how loyal the user base is.")
if need(fu, "account data"):
    # ---- 12 account KPIs (full history, last 30 days / 7 days)
    na = u_daily["new_accounts"].astype(float)
    da = u_daily["daily_active_accounts"].astype(float)
    n30, n30p = na.iloc[-30:], na.iloc[-60:-30]
    d30 = da.iloc[-30:]
    daa_ath, daa_ath_day = da.max(), u_daily["date"].iloc[int(da.values.argmax())]
    acq_mom = pchg(na.iloc[-7:].mean(), na.iloc[-14:-7].mean())
    daa_mom = pchg(da.iloc[-7:].mean(), da.iloc[-14:-7].mean())
    acq_vol = n30.std() / n30.mean() * 100 if n30.mean() else np.nan
    daa_vol = d30.std() / d30.mean() * 100 if d30.mean() else np.nan
    acq_cons = (na.diff().iloc[-30:] > 0).mean() * 100
    daa_ath_ratio = da.iloc[-7:].mean() / daa_ath * 100 if daa_ath else np.nan
    SZ = dict(value_size=22, height=150)

    k = st.columns(6)
    kpi_card(k[0], "New Accounts (30D)", fmt_int(n30.sum()), "Sum of new accounts, last 30 days", **SZ)
    kpi_card(k[1], "Avg Daily Acquisition", fmt_int(n30.mean()), "Avg new accounts per day (30D)", **SZ)
    g = pchg(n30.sum(), n30p.sum())
    txt, clr = change_sub(g, "previous 30D")
    kpi_card(k[2], "Acquisition Growth (30D)", "—" if g is None else f"{g:+.1f}%", txt, clr, **SZ)
    kpi_card(k[3], "Average DAA (30D)", fmt_int(d30.mean()), "Avg daily active accounts", **SZ)
    kpi_card(k[4], "DAA / New Accounts", f"{d30.mean() / n30.mean():.0f}x" if n30.mean() else "—",
             "Avg DAA ÷ avg daily new accounts (30D)", **SZ)
    kpi_card(k[5], "DAA ATH", fmt_int(daa_ath), f"Reached on {daa_ath_day:%Y-%m-%d}", **SZ)
    k = st.columns(6)
    txt, clr = change_sub(acq_mom, "previous 7d")
    kpi_card(k[0], "Acquisition Momentum", "—" if acq_mom is None else f"{acq_mom:+.1f}%", txt, clr, **SZ)
    txt, clr = change_sub(daa_mom, "previous 7d")
    kpi_card(k[1], "DAA Momentum", "—" if daa_mom is None else f"{daa_mom:+.1f}%", txt, clr, **SZ)
    kpi_card(k[2], "Acquisition Volatility", f"{acq_vol:.0f}%" if pd.notna(acq_vol) else "—",
             "Std dev ÷ mean of new accounts (30D)", **SZ)
    kpi_card(k[3], "DAA Volatility", f"{daa_vol:.0f}%" if pd.notna(daa_vol) else "—",
             "Std dev ÷ mean of DAA (30D)", **SZ)
    kpi_card(k[4], "Acquisition Consistency", f"{acq_cons:.0f}%",
             "Days with higher new accounts than the day before (30D)", **SZ)
    kpi_card(k[5], "DAA / ATH Ratio", f"{daa_ath_ratio:.0f}%" if pd.notna(daa_ath_ratio) else "—",
             "Avg DAA of last 7 days ÷ DAA ATH", **SZ)

    c1, c2 = st.columns(2)
    with c1:
        fa = f8 if not f8.empty else fu
        show(lines(fa, ["daily_active_accounts", "dau_7d_avg"] if not f8.empty else ["daily_active_accounts"],
                   ["Daily active", "7d avg"] if not f8.empty else ["Daily active"],
                   "Daily Active Accounts", "Accounts", ["#b9d6fb", PRIMARY]))
    with c2:
        show(bars(fu, "date", "new_accounts", "New Accounts per Day", "Accounts"))
    c1, c2 = st.columns(2)
    with c1:
        show(area1(fu, "cumulative_accounts", "Cumulative", "Cumulative Accounts Over Time", "Accounts"))
    with c2:
        if need(f8, "activity data"):
            show(lines(f8, ["active_accounts_7d", "active_accounts_30d"], ["Unique active (7d)", "Unique active (30d)"],
                       "Rolling Unique Active Accounts", "Accounts", [PRIMARY, "#f58518"]))
    c1, c2 = st.columns(2)
    with c1:
        if need(f8, "activity data"):
            show(lines(f8, ["stickiness"], ["DAU / 30d active"], T("Stickiness Over Time", "Daily active ÷ 30d actives"), "%", [PRIMARY]))
    with c2:
        if need(f8, "activity data"):
            d = f8.assign(dow=f8["date"].dt.dayofweek).groupby("dow")["daily_active_accounts"].mean().reindex(range(7))
            show(bars(pd.DataFrame({"day": DOW, "avg": d.values}), "day", "avg", "Average Daily Active Accounts by Weekday",
                      "Accounts", fmt=fmt_int))
    # periodic aggregates: Active = New + Returning (Active >= New in every row of the data)
    um = u_month[(u_month["date"] >= START.replace(day=1)) & (u_month["date"] <= END)] if not u_month.empty else u_month
    uw = u_week[(u_week["date"] >= START - pd.Timedelta(days=6)) & (u_week["date"] <= END)] if not u_week.empty else u_week

    def new_vs_returning(df, xcol, title):
        d = df.assign(returning=df["daily_active_accounts"] - df["new_accounts"])
        fig = go.Figure()
        fig.add_bar(x=d[xcol], y=d["new_accounts"], name="New Accounts", marker_color=PRIMARY)
        fig.add_bar(x=d[xcol], y=d["returning"], name="Returning Accounts", marker_color="#f58518")
        fig.add_scatter(x=d[xcol], y=d["daily_active_accounts"], name="Active Accounts", mode="lines+markers",
                        line=dict(color="#1a1a1a", width=2))
        fig.update_layout(barmode="stack", title=title, xaxis_title=None, yaxis_title="Accounts")
        return fig

    c1, c2 = st.columns(2)
    with c1:
        if not um.empty:
            um = um.assign(month=um["date"].dt.strftime("%Y-%m"))
            show(new_vs_returning(um, "month", T("Monthly Active Accounts: New vs Returning",
                                                 "Line = Active Accounts (New + Returning)")))
    with c2:
        if not uw.empty:
            uw = uw.assign(week=uw["date"].dt.strftime("%Y-%m-%d"))
            show(new_vs_returning(uw, "week", T("Weekly Active Accounts: New vs Returning",
                                                "Week start · line = Active Accounts (New + Returning)")))
    if not u_quarter.empty:
        st.subheader("Quarterly Summary")
        q = u_quarter.assign(Quarter=u_quarter["date"].dt.to_period("Q").astype(str),
                             returning=u_quarter["daily_active_accounts"] - u_quarter["new_accounts"])[
            ["Quarter", "daily_active_accounts", "new_accounts", "returning", "cumulative_accounts"]]
        st.dataframe(q.rename(columns={"daily_active_accounts": "Unique Active", "new_accounts": "New Accounts",
                                       "returning": "Returning Accounts", "cumulative_accounts": "Cumulative Accounts"}),
                     use_container_width=True, hide_index=True)
    st.caption("Weekly, monthly and quarterly rows count unique active accounts in the period. "
               "The latest week/month/quarter is incomplete. Returning Accounts = Active − New "
               "(new accounts are active in the period they join; Active ≥ New in every row of the data).")

st.divider()

# ═════════════════════════ Capital Flows ═════════════════════════════
section("Capital Flows (Settlement Pools)", "Net deposits and withdrawals in settlement pools, split between brand-new users and returning users.")
if need(f8, "flow data"):
    c1, c2 = st.columns(2)
    with c1:
        show(stack(f8, ["new_user_flow_usd", "returning_user_flow_usd"], ["New users", "Returning users"],
                   "Daily Net USD Flow: New VS Returning Users", colors=[PRIMARY, "#f58518"], ytitle="USD"))
    with c2:
        show(bars(f8, "date", "net_flow", "Daily Total Net Flow", "USD", pn=True))
    c1, c2 = st.columns(2)
    with c1:
        show(lines(f8, ["cum_net_flow", "cum_new_flow", "cum_returning_flow"], ["Total", "New users", "Returning users"],
                   "Cumulative Net Flow", "USD", [PRIMARY, "#54a24b", "#f58518"], hline=0))
    with c2:
        show(lines(f8, ["net_flow_30d"], ["30d net flow"], "Rolling 30-day Net Flow", "USD", [PRIMARY], hline=0))
    c1, c2 = st.columns(2)
    with c1:
        mm = monthly(f8, ["net_flow"])
        show(bars(mm, "month", "net_flow", "Monthly Net Flow", "USD", pn=True))
    with c2:
        mm = monthly(f8, ["new_user_flow_usd", "returning_user_flow_usd"])
        show(stack(mm, ["new_user_flow_usd", "returning_user_flow_usd"], ["New users", "Returning users"],
                   "Monthly Flow by User Type", colors=[PRIMARY, "#f58518"], ytitle="USD", x="month"))
    show(lines(f8, ["flow_per_new_account"], ["USD per new account"], "Average First-day Inflow per New Account", "USD", [PRIMARY]))
    note_box("Positive values are net deposits; negative values are net withdrawals. New-user flow is always ≥ 0; "
             "returning-user flow is the volatile part and drives most outflow days.")

st.divider()

# ═════════════════════════ Pool Lifecycle ════════════════════════════
section("Settlement-Pool Lifecycle", "How settlement pools move between live (funded), dormant (emptied) and unactivated (never funded) states over time.")
if need(f9, "pool lifecycle data"):
    pc = ["live_pools", "dormant_pools", "unactivated_pools"]
    pn_ = ["Live", "Dormant", "Unactivated"]
    pcol = [PRIMARY, "#f58518", "#bab0ac"]
    c1, c2 = st.columns(2)
    with c1:
        show(stack(f9, pc, pn_, "Pools by Lifecycle State", kind="area", colors=pcol, ytitle="Pools"))
    with c2:
        show(stack(f9, pc, pn_, "Normalized Pools by Lifecycle State", kind="area", norm=True, colors=pcol))
    c1, c2 = st.columns(2)
    with c1:
        s = f9[pc].iloc[-1]
        s.index = pn_
        show(pie(s, "Latest Pool State Distribution", dict(zip(pn_, pcol))))
    with c2:
        show(lines(f9, ["live_ratio"], ["Live ÷ activated"], "Share of Activated Pools Still Holding a Balance (%)", "%", [PRIMARY]))
    c1, c2 = st.columns(2)
    with c1:
        show(lines(f9, ["activation_rate"], ["Activation rate"], T("Activation Rate Over Time", "Funded pools ÷ all pools (%)"), "%", [PRIMARY]))
    with c2:
        d = f9.copy()
        d["net_live"] = d["live_pools"].diff()
        show(bars(d, "date", "net_live", "Daily Change in Live Pools", "Pools", pn=True))
    st.caption("Live = activated and holding a balance · Dormant = activated and now empty · "
               "Unactivated = created but never funded.")

st.divider()

# ═══════════════════════════ Top Pools ═══════════════════════════════
section("Top Settlement Pools by Balance", "Who holds the most capital: concentration among the 1,000 largest pools, their balances, lifetime flows and activity.")
if need(d10, "pool snapshot"):
    k = st.columns(4)
    if TOTAL_POOL_BALANCE:
        for col, n in zip(k, (1, 10, 100, 1000)):
            sh = d10["balance_usd"].head(n).sum() / TOTAL_POOL_BALANCE * 100
            kpi_card(col, f"Top {n} Pool{'s' if n > 1 else ''} Share", f"{sh:.2f}%",
                     f"Balance: {fmt_usd(d10['balance_usd'].head(n).sum())}")
    c1, c2 = st.columns(2)
    with c1:
        t = d10.head(20).sort_values("balance_usd")
        fig = px.bar(t, x="balance_usd", y="short", orientation="h", color_discrete_sequence=[PRIMARY],
                     text=t["balance_usd"].map(fmt_usd), title="Top 20 Pools by Balance")
        fig.update_traces(textposition="inside", insidetextanchor="end", textfont=dict(color="white", size=12))
        fig.update_layout(yaxis_title=None, xaxis_title="USD")
        show(fig, 560)
    with c2:
        if TOTAL_POOL_BALANCE:
            fig = px.line(d10, x="rank", y="cum_share", title="Cumulative Share of Total Pool Balances by Rank",
                          color_discrete_sequence=[PRIMARY])
            fig.update_layout(xaxis_title="Pool rank", yaxis_title="Cumulative share (%)")
            show(fig, 560)
    c1, c2 = st.columns(2)
    bal_bins = [0, 30e3, 50e3, 100e3, 250e3, 500e3, 1e6, 1e12]
    bal_labels = ["<$30K", "$30–50K", "$50–100K", "$100–250K", "$250–500K", "$0.5–1M", ">$1M"]
    bal_bucket = pd.cut(d10["balance_usd"], bins=bal_bins, labels=bal_labels)
    with c1:
        held = d10.groupby(bal_bucket, observed=False)["balance_usd"].sum().reindex(bal_labels)
        show(exploded_pie(held, T("Balance Distribution of the Top 1,000 Pools",
                                  "Share of the combined balance held in each size bucket")))
    with c2:
        cnt = bal_bucket.value_counts().reindex(bal_labels)
        show(exploded_pie(cnt, T("Pools by Balance Bucket", "Share of the 1,000 pools in each size bucket")))
    c1, c2 = st.columns(2)
    with c1:
        sc = d10[(d10["lifetime_inflow_usd"] > 0) & (d10["lifetime_outflow_usd"] > 0)]
        fig = px.scatter(sc, x="lifetime_inflow_usd", y="lifetime_outflow_usd", size="balance_usd", color="active_days",
                         hover_name="short", log_x=True, log_y=True, color_continuous_scale="Blues",
                         title="Lifetime Inflow vs Outflow (bubble = balance, colour = active days)")
        fig.update_layout(xaxis_title="Lifetime inflow (USD)", yaxis_title="Lifetime outflow (USD)")
        show(fig)
    with c2:
        day_bins = [0, 1, 7, 30, 90, 180, 365, 1e5]
        day_labels = ["1 day", "2–7 days", "8–30 days", "31–90 days", "91–180 days", "181–365 days", ">365 days"]
        ad = pd.cut(d10["active_days"], bins=day_bins, labels=day_labels).value_counts().reindex(day_labels)
        show(exploded_pie(ad, T("Active Days Distribution", "Share of the 1,000 pools by number of active days")))
    st.subheader("Top 1,000 Pools")
    tbl = d10[["rank", "wallet_address", "state", "balance_usd", "pct_of_total", "lifetime_inflow_usd",
               "lifetime_outflow_usd", "net_flow_usd", "turnover_x", "active_days", "wallet_url"]].rename(columns={
        "rank": "Rank", "wallet_address": "Wallet", "state": "State", "balance_usd": "Balance (USD)",
        "pct_of_total": "Share of All Pools %", "lifetime_inflow_usd": "Lifetime Inflow (USD)",
        "lifetime_outflow_usd": "Lifetime Outflow (USD)", "net_flow_usd": "Net Flow (USD)",
        "turnover_x": "Turnover (×)", "active_days": "Active Days", "wallet_url": "Explorer"})
    st.dataframe(tbl, use_container_width=True, hide_index=True, column_config={
        "Balance (USD)": st.column_config.NumberColumn(format="$%.0f"),
        "Share of All Pools %": st.column_config.ProgressColumn(format="%.3f%%", min_value=0,
                                                                max_value=float(d10["pct_of_total"].max())),
        "Lifetime Inflow (USD)": st.column_config.NumberColumn(format="$%.0f"),
        "Lifetime Outflow (USD)": st.column_config.NumberColumn(format="$%.0f"),
        "Net Flow (USD)": st.column_config.NumberColumn(format="$%.0f"),
        "Turnover (×)": st.column_config.NumberColumn(format="%.1f"),
        "Explorer": st.column_config.LinkColumn("Explorer", display_text="Arbiscan ↗"),
    })
    st.download_button("⬇️ Download top pools (CSV)", tbl.to_csv(index=False).encode("utf-8"),
                       file_name="variational_top_pools.csv", mime="text/csv")
    st.caption("Snapshot of the 1,000 largest pools out of ~180K. Addresses are public on-chain data (Arbitrum). "
               "Turnover = (lifetime inflow + outflow) ÷ current balance.")

st.divider()

# ═════════════════════════ Data & Checks ═════════════════════════════
section("Data Explorer & Consistency Checks")
datasets = {
    "Volume & OI by category": d1, "Long / short": d2, "Slippage": d3, "TradFi volume & OI (perp/swap)": d4,
    "TradFi OI (taker / OLP)": d5, "TVL by component": d6, "Accounts (all grains)": d7,
    "Flows & activity": d8, "Pool lifecycle": d9, "Top 1,000 pools": d10.drop(columns=["short"], errors="ignore"),
}
pick = st.selectbox("Dataset", list(datasets))
dfx = datasets[pick]
if dfx.empty:
    st.info("This dataset could not be loaded.")
else:
    st.dataframe(dfx, use_container_width=True, hide_index=True)
    st.download_button("⬇️ Download dataset (CSV)", dfx.to_csv(index=False).encode("utf-8"),
                       file_name=f"variational_{pick.lower().replace(' ', '_').replace('/', '')}.csv", mime="text/csv")

with st.expander("Consistency checks between APIs"):
    rows = []

    def rel(a, b):
        d = (a - b).abs()
        return float((d / b.abs().replace(0, np.nan)).max() * 100)

    if not d1.empty and not d2.empty:
        m = d1.merge(d2, on="date")
        rows.append(("OI by category (sum) vs long + short OI",
                     rel(m["oi_total"], m["total_long_oi"] + m["total_short_oi"])))
        rows.append(("`oi_olp` vs sum of category OI", rel(m["oi_olp"], m["oi_total"])))
    if not d1.empty and not d4p.empty:
        m = d1.merge(d4p, on="date", suffixes=("", "_t"))
        rows.append(("RWA volume (API 1) vs TradFi perp + swap volume (API 4)", rel(m["volume_rwa"], m["volume_total_t"])))
        rows.append(("RWA OI (API 1) vs TradFi perp + swap OI (API 4)", rel(m["oi_rwa"], m["oi_total_t"])))
    if not d5.empty and not d1.empty:
        m = d1.merge(d5, on="date")
        rows.append(("RWA OI (API 1) vs TradFi taker OI (API 5)", rel(m["oi_rwa"], m["tradfi_taker_oi"])))
        rows.append(("TradFi taker OI vs OLP OI", rel(d5["tradfi_taker_oi"], d5["olp_oi"])))
    if not d6.empty:
        rows.append(("Total TVL vs sum of components", rel(d6["total_tvl_usd"], d6["tvl_sum_components"])))
    if not d8.empty and not u_daily.empty:
        m = d8.merge(u_daily, on="date", suffixes=("", "_u"))
        rows.append(("Cumulative accounts (API 8) vs daily rows of API 7", rel(m["cumulative_accounts"], m["cumulative_accounts_u"])))
    if rows:
        st.dataframe(pd.DataFrame(rows, columns=["Check", "Max relative difference (%)"]),
                     use_container_width=True, hide_index=True,
                     column_config={"Max relative difference (%)": st.column_config.NumberColumn(format="%.4f")})
    st.caption("Values near 0 mean the two sources agree. Small non-zero values usually come from rounding or timing.")

if LOAD_ERRORS:
    with st.expander("⚠️ APIs that failed to load"):
        for k, e in LOAD_ERRORS.items():
            st.write(f"**{k}**: {e}")

# =========================================================
# METRIC GLOSSARY — RENDERED AT THE BOTTOM OF THE PAGE
# =========================================================
def render_metric_glossary():
    box = st.expander("Metric Glossary")
    box.markdown(
        """
        - **Trading Volume:** Daily notional volume across Variational markets, split into Crypto Majors, TradFi/RWA and Other. Total = sum of the three.
        - **Open Interest (OI):** Total value of open positions. Total OI = Crypto Majors + TradFi/RWA + Other, equal to the OLP's OI because the OLP is the counterparty to every taker position.
        - **OLP (Omni Liquidity Pool):** Variational's liquidity pool that takes the other side of trades.
        - **Long / Short Ratio:** Total long OI ÷ total short OI. Above 1 means longs dominate.
        - **Net Long:** Long OI − Short OI.
        - **Slippage (bps):** Price impact of a trade versus the reference price, in basis points (1 bps = 0.01%), per ticker.
        - **TradFi / RWA:** Markets on real-world assets such as stocks, commodities and FX. Perp = perpetual contracts; Swap = swap-style markets launched on 2026-08-31.
        - **Gross OI (TradFi):** Open interest of TradFi markets; Taker OI equals OLP OI by construction.
        - **TVL:** On-chain balances priced in USD: Settlement Pool, Core OLP Vault, Treasury, Referral Reward Pool and OLP Hedging (EVM).
        - **OI / TVL:** Open interest relative to locked value, a utilisation measure. **Volume / TVL:** capital efficiency.
        - **Accounts:** Daily active, new and cumulative accounts. In weekly/monthly/quarterly rows, "active" means unique active accounts in that period.
        - **Stickiness:** Daily active accounts ÷ unique active accounts over the last 30 days.
        - **Net USD Flow:** Daily net deposits into settlement pools, split by accounts that were new that day and returning accounts. Negative = net withdrawals.
        - **Pool Lifecycle:** Live (funded, holds a balance), Dormant (funded before, now empty), Unactivated (created, never funded).
        - **Top Pools:** The 1,000 largest settlement pools by balance with their share of all pools, lifetime inflow/outflow and active days.
        """
    )


st.markdown("---")
render_metric_glossary()

st.markdown(
    f"""
    <div style="background:linear-gradient(180deg,#f3f8fe 0%,#dcebfd 100%); border:1.5px solid {ABOUT_COLOR};
                border-left:6px solid {ABOUT_COLOR}; border-radius:12px; padding:14px 18px; margin:18px 0 6px 0;
                color:#1a1a1a; font-size:15px; line-height:1.6;">
        <b>Support our work.</b> Maintaining this dashboard — keeping the data pipeline running and building new
        analytics — takes continuous effort. If you find it valuable, we would greatly appreciate your support,
        whether financial, through feedback, or by sharing it with others. Every contribution helps us keep
        improving it. A donation address is provided below.
    </div>
    """,
    unsafe_allow_html=True,
)

st.markdown("")
st.markdown(
    """
    <!-- Support / Tips Box -->
    <div style="
        background-color: #F5F5F5;
        border-left: 5px solid #4898f5;
        padding: 12px;
        border-radius: 10px;
        margin-top: 10px;
        font-size: 15px;
        color: #333;
    ">
        🎁 <b>Support / Tips:</b><br>
        <code>0x621bd661e3d57da1c8237209824827f1027abf62</code>
    </div>
    """,
    unsafe_allow_html=True,
)

st.caption(f"Data through: {DATA_MAX:%Y-%m-%d} · Source: Entropy Advisors public API (variational.entropyadvisors.com)")
