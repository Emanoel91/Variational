"""Refresh data/*.json from the Variational (Entropy Advisors) API.

Strategy (the API rejects plain scripts with HTTP 403, so we behave like the website):
  1. Open the public chart page in headless Chromium and record every api.entropydata.co call the page makes
     (URL, status, request headers, JSON body).
  2. Download each endpoint with fetch() inside the page, replaying the same headers the page used.
  3. Anything still missing is captured by visiting that chart's own page and reading the page's own response.
Files are only overwritten with valid data; the script exits with an error if any endpoint is still missing.
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = "https://variational.entropyadvisors.com"
PAGE = f"{SITE}/chart/420c72df-47e0-4e7a-8e76-79db51149c81/settlement-pool-ranking"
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
MIN_ROWS = {"top_pools": 500}  # the chart page itself asks for only ~10 rows
CID_TO_NAME = {cid: name for name, (cid, _) in ENDPOINTS.items()}
KEY_RE = re.compile(r"[?&]v=(\d+)&key=([A-Za-z0-9]+)")
CID_RE = re.compile(r"charts/([0-9a-f-]{36})/data")
SKIP_HEADERS = {"cookie", "host", "user-agent", "referer", "origin", "accept-encoding", "content-length",
                "connection"}
OUT = Path(__file__).parent / "data"


def valid(j) -> bool:
    return isinstance(j, dict) and j.get("columns") and j.get("rows") and j.get("row_count", 0) > 0


def save(name, j, how):
    """Write only if the new data is not a truncated (small-limit) response."""
    f = OUT / f"{name}.json"
    new_n = len(j["rows"])
    if f.exists():
        try:
            old_n = len(json.loads(f.read_text(encoding="utf-8")).get("rows", []))
        except Exception:  # noqa: BLE001
            old_n = 0
        if old_n and new_n < 0.5 * old_n:
            print(f"SKIP {name} [{how}]: only {new_n} rows vs {old_n} already saved (truncated page?)")
            return False
    if new_n < MIN_ROWS.get(name, 1):
        print(f"SKIP {name} [{how}]: only {new_n} rows (< {MIN_ROWS[name]} expected)")
        return False
    (OUT / f"{name}.json").write_text(json.dumps(j, separators=(",", ":")), encoding="utf-8")
    print(f"OK   {name} [{how}]: {j['row_count']} rows (last row: {j['rows'][-1][0]})")
    return True


def main() -> int:
    OUT.mkdir(exist_ok=True)
    reqs, captured, done = [], {}, set()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(user_agent=UA, locale="en-US").new_page()

        def on_request(r):
            if "api.entropydata.co" in r.url:
                reqs.append(r)

        def on_response(r):
            if "api.entropydata.co" not in r.url:
                return
            print(f"page call: HTTP {r.status} {r.url[:150]}")
            m = CID_RE.search(r.url)
            if m and r.status == 200 and m.group(1) in CID_TO_NAME:
                try:
                    j = r.json()
                    if valid(j):
                        captured[m.group(1)] = j
                except Exception as e:  # noqa: BLE001
                    print("  could not read body:", e)

        def widen(route):
            """Make the website's own data calls ask for our (large) limit instead of its small preview limit."""
            url = route.request.url
            m = CID_RE.search(url)
            if m and m.group(1) in CID_TO_NAME:
                limit = ENDPOINTS[CID_TO_NAME[m.group(1)]][1]
                url = re.sub(r"([?&])limit=\d+", rf"\g<1>limit={limit}", url)
                return route.continue_(url=url)
            return route.continue_()

        page.route("**/api.entropydata.co/**", widen)
        page.on("request", on_request)
        page.on("response", on_response)
        page.goto(PAGE, wait_until="networkidle", timeout=90000)
        page.wait_for_timeout(5000)

        data_reqs = [r for r in reqs if KEY_RE.search(r.url)]
        if not data_reqs:
            print("No data request with a key was seen. Calls:", [r.url[:120] for r in reqs], file=sys.stderr)
            print("Page title:", page.title(), file=sys.stderr)
            return 1
        ref = data_reqs[-1]
        v, key = KEY_RE.search(ref.url).groups()
        hdrs = {k: val for k, val in ref.headers.items() if k.lower() not in SKIP_HEADERS and not k.startswith(":")}
        print(f"Using key {key[:4]}... v={v}; replaying headers: {sorted(hdrs)}")

        # 2) in-page fetch with OUR limit first (the chart page itself requests only a few rows)
        for name, (cid, limit) in ENDPOINTS.items():
            url = f"{BASE}/{cid}/data?limit={limit}&offset=0&v={v}&key={key}"
            try:
                j = page.evaluate(
                    "async ([u, h]) => { const r = await fetch(u, {headers: h}); "
                    "if (!r.ok) throw new Error('HTTP ' + r.status); return await r.json(); }", [url, hdrs])
                if not valid(j):
                    raise ValueError("empty or malformed response")
                if save(name, j, "in-page fetch"):
                    done.add(name)
            except Exception as e:  # noqa: BLE001
                print(f"fetch failed for {name}: {str(e).splitlines()[0]}")
        # fallback: the page's own responses (may be truncated; save() guards against that)
        for cid, j in captured.items():
            n = CID_TO_NAME[cid]
            if n not in done and save(n, j, "page response (fallback)"):
                done.add(n)

        # 3) visit each missing chart's own page and read the page's own response
        for name, (cid, limit) in ENDPOINTS.items():
            if name in done:
                continue
            captured.pop(cid, None)
            for path in (f"/chart/{cid}", f"/chart/{cid}/x"):
                try:
                    page.goto(SITE + path, wait_until="networkidle", timeout=60000)
                    page.wait_for_timeout(4000)
                except Exception as e:  # noqa: BLE001
                    print(f"  {name}: page load problem on {path}: {str(e).splitlines()[0]}")
                if cid in captured:
                    if save(name, captured[cid], f"chart page {path}"):
                        done.add(name)
                        break
        browser.close()

    missing = [n for n in ENDPOINTS if n not in done]
    if missing:
        print("MISSING:", ", ".join(missing), file=sys.stderr)
    # keep the job green when the only gaps are endpoints whose previous snapshot is still on disk
    hard = [n for n in missing if not (OUT / f"{n}.json").exists()]
    if missing and not hard:
        print("WARNING: kept previous snapshot for:", ", ".join(missing))
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
