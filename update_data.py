"""Refresh data/*.json from the Variational (Entropy Advisors) API.

Opens the public chart page in headless Chromium (the page itself holds the current API key),
then downloads every endpoint with fetch() *inside the page*, exactly as the website does.
Only overwrites a file when the new download is valid; exits with an error if any endpoint fails.
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGE = "https://variational.entropyadvisors.com/chart/420c72df-47e0-4e7a-8e76-79db51149c81/settlement-pool-ranking"
BASE = "https://api.entropydata.co/public/sites/variational.entropyadvisors.com/charts"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/158.0.0.0 Safari/537.36")
# name: (chart id, limit)
ENDPOINTS = {
    "volume_oi": ("87aae76e-43d9-4f35-a414-8ceadfc38a2d", 100000),
    "long_short": ("cde50169-ec15-418e-a5a0-bba0f0d87cbc", 100000),
    "slippage": ("6bacf209-768d-4a87-8af3-2cb073feebb7", 100000),
    "tradfi_vol": ("c08dbd64-ad91-4cae-aa49-b97e5c6a14bc", 100000),
    "tradfi_oi": ("3011b4f3-8d1b-48e4-b0dd-4f785660197f", 100000),
    "tvl": ("0b31ff93-eb83-425c-8fe6-1dd22ea24033", 100000),
    "accounts": ("dd8e4922-e842-4c9c-8a24-1577baea1d77", 100000),
    "flows": ("b3e2b1ab-3d80-4c8d-8557-24204600101e", 100000),
    "pool_states": ("aff12ab3-647f-4172-934e-165ac883483f", 100000),
    "top_pools": ("420c72df-47e0-4e7a-8e76-79db51149c81", 1000),
}
KEY_RE = re.compile(r"[?&]v=(\d+)&key=([A-Za-z0-9]+)")
OUT = Path(__file__).parent / "data"


def valid(j) -> bool:
    return isinstance(j, dict) and j.get("columns") and j.get("rows") and j.get("row_count", 0) > 0


def main() -> int:
    OUT.mkdir(exist_ok=True)
    seen = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(user_agent=UA).new_page()
        page.on("request", lambda r: seen.append(r.url) if "api.entropydata.co" in r.url else None)
        pairs = []
        for attempt in range(1, 4):
            seen.clear()
            try:
                page.goto(PAGE, wait_until="networkidle", timeout=90000)
                page.wait_for_timeout(5000)
            except Exception as e:  # noqa: BLE001
                print(f"attempt {attempt}: page load problem: {e}", file=sys.stderr)
            pairs = [m for u in seen for m in KEY_RE.findall(u)]
            print(f"attempt {attempt}: {len(seen)} API requests seen, {len(pairs)} with a key")
            if pairs:
                break
            page.wait_for_timeout(5000)
        if not pairs:
            print("No API request with a key was seen on the page. Requests seen:", seen[:10], file=sys.stderr)
            print("Page title:", page.title(), file=sys.stderr)
            return 1
        v, key = pairs[-1]
        print(f"Using key {key[:4]}... v={v}")
        failed = []
        for name, (cid, limit) in ENDPOINTS.items():
            url = f"{BASE}/{cid}/data?limit={limit}&offset=0&v={v}&key={key}"
            err = None
            for attempt in range(1, 4):
                try:
                    j = page.evaluate("async u => { const r = await fetch(u); "
                                      "if (!r.ok) throw new Error('HTTP ' + r.status); return await r.json(); }", url)
                    if not valid(j):
                        raise ValueError("empty or malformed response")
                    (OUT / f"{name}.json").write_text(json.dumps(j, separators=(",", ":")), encoding="utf-8")
                    print(f"OK   {name}: {j['row_count']} rows (last row: {j['rows'][-1][0] if j['rows'] else '-'})")
                    err = None
                    break
                except Exception as e:  # noqa: BLE001
                    err = e
                    page.wait_for_timeout(4000 * attempt)
            if err is not None:
                failed.append(name)
                print(f"FAIL {name}: {err}", file=sys.stderr)
        browser.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
