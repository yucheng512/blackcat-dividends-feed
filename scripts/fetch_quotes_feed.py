#!/usr/bin/env python3
"""Fetch daily multi-market stock/ETF/China-fund quotes and FX rates to TWD."""

import datetime
import json
import pathlib
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
WATCHLIST_PATH = ROOT / "data" / "quotes" / "watchlist.json"
OUT_PATH = ROOT / "data" / "quotes" / "quotes_feed.json"

MARKET_CURRENCY = {
    "台股": "TWD",
    "美股": "USD",
    "日股": "JPY",
    "韓股": "KRW",
    "陸股": "CNY",
    "港股": "HKD",
    "中國基金": "CNY",
}

FX_PAIRS = [
    ("USD", "USDTWD=X", 33.0),
    ("CNY", "CNYTWD=X", 4.95),
    ("HKD", "HKDTWD=X", 4.24),
    ("JPY", "JPYTWD=X", 0.21),
    ("KRW", "KRWTWD=X", 0.023),
]


def fetch_json(url, headers=None, timeout=10):
    req_headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
        "Accept": "application/json, text/plain, */*",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_yahoo_chart(yahoo_symbol):
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(yahoo_symbol)
        + "?interval=1d&range=7d"
    )
    data = fetch_json(url)
    result = (data.get("chart", {}).get("result") or [None])[0]
    if not result:
        return None
    meta = result.get("meta", {})
    raw_closes = (
        result.get("indicators", {}).get("quote", [{}])[0].get("close") or []
    )
    closes = [float(c) for c in raw_closes if isinstance(c, (int, float))]

    price = meta.get("regularMarketPrice")
    if not isinstance(price, (int, float)) or price <= 0:
        price = closes[-1] if closes else 0.0
    price = float(price)

    prev_close = price
    if len(closes) >= 2:
        last_close = closes[-1]
        if last_close and abs(price - last_close) / last_close < 0.0001:
            prev_close = closes[-2]
        else:
            prev_close = last_close
    elif isinstance(meta.get("chartPreviousClose"), (int, float)) and meta["chartPreviousClose"] > 0:
        prev_close = float(meta["chartPreviousClose"])

    return {
        "price": round(price, 4),
        "prevClose": round(float(prev_close or price), 4),
        "currency": meta.get("currency") or "USD",
    }


def yahoo_candidates(symbol, market):
    s = symbol.upper()
    if market == "台股":
        return [f"{s}.TW", f"{s}.TWO"]
    if market == "美股":
        return [s]
    if market == "日股":
        return [f"{s}.T"]
    if market == "韓股":
        return [f"{s.zfill(6)}.KS", f"{s.zfill(6)}.KQ"]
    if market == "港股":
        hk4 = s.lstrip("0").zfill(4) if s.isdigit() else s
        hk5 = s.zfill(5) if s.isdigit() else s
        return [f"{hk4}.HK"] if hk4 == hk5 else [f"{hk4}.HK", f"{hk5}.HK"]
    if market == "陸股":
        cn = s.zfill(6) if s.isdigit() else s
        return [f"{cn}.SS", f"{cn}.SZ"] if cn.startswith(("6", "5", "9")) else [f"{cn}.SZ", f"{cn}.SS"]
    return [s]


def fetch_china_fund(code):
    c = str(code).strip().zfill(6)
    url = f"https://api.fund.eastmoney.com/f10/lsjz?fundCode={urllib.parse.quote(c)}&pageIndex=1&pageSize=2"
    data = fetch_json(url, headers={"Referer": "https://fundf10.eastmoney.com/"})
    rows = (data.get("Data") or {}).get("LSJZList") or []
    if not rows:
        return None
    latest = rows[0]
    prev = rows[1] if len(rows) > 1 else latest
    return {
        "price": round(float(latest["DWJZ"]), 4),
        "prevClose": round(float(prev.get("DWJZ") or latest["DWJZ"]), 4),
        "currency": "CNY",
        "asOf": latest.get("FSRQ") or "",
    }


def main():
    watchlist = json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))
    prev_feed = {}
    if OUT_PATH.exists():
        try:
            prev_feed = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        except Exception:
            prev_feed = {}

    fx_rates = {"TWD": {"rate": 1.0, "prevRate": 1.0}}
    for curr, y_sym, fallback in FX_PAIRS:
        try:
            ch = fetch_yahoo_chart(y_sym)
            if ch and ch["price"] > 0:
                fx_rates[curr] = {"rate": ch["price"], "prevRate": ch["prevClose"]}
                continue
        except Exception:
            pass
        old = (prev_feed.get("fxRates") or {}).get(curr)
        fx_rates[curr] = old if old else {"rate": fallback, "prevRate": fallback}

    quotes = {}
    for item in watchlist.get("items", []):
        market = item["market"]
        symbol = item["symbol"]
        name = item.get("name") or symbol
        key = f"{market}:{symbol}"
        currency = MARKET_CURRENCY.get(market, "TWD")

        fetched = None
        if market == "中國基金":
            try:
                fetched = fetch_china_fund(symbol)
            except Exception as exc:
                print(f"[warn] China fund {symbol}: {exc}")
        else:
            for cand in yahoo_candidates(symbol, market):
                try:
                    ch = fetch_yahoo_chart(cand)
                    if ch and ch["price"] > 0:
                        fetched = ch
                        break
                except Exception:
                    continue

        if fetched and fetched["price"] > 0:
            quotes[key] = {
                "market": market,
                "symbol": symbol,
                "name": name,
                "currency": currency,
                "price": fetched["price"],
                "prevClose": fetched["prevClose"],
                "asOf": fetched.get("asOf", ""),
            }
        elif key in (prev_feed.get("quotes") or {}):
            quotes[key] = prev_feed["quotes"][key]

        time.sleep(0.08)

    output = {
        "version": 1,
        "updatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "quoteCount": len(quotes),
        "fxRates": fx_rates,
        "quotes": quotes,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(quotes)} quotes and {len(fx_rates)} FX rates to {OUT_PATH}")


if __name__ == "__main__":
    main()
