#!/usr/bin/env python3
"""
BlackCat Ledger (黑貓記帳) — Daily TW & US Stock/ETF Dividend Feed Builder
Zero external dependencies (Python 3 stdlib only).

Sources:
1. TWSE STOCK_DAY_ALL + TPEx dailyQuotes -> Full TW listed/OTC symbol directory (~2,300+ symbols)
2. TWSE RWD etfDiv -> All TWSE ETF dividend announcements (exact Ex-Date + exact Pay-Date + Cash Amount)
3. TWSE RWD TWT48U + TPEx bulletin/prePost -> Upcoming ex-dividend announcements for TW stocks & OTC ETFs
4. Yahoo Taiwan Stock (/quote/{sym}/dividend) -> Exact cashPayDate enrichment for popular TW stocks & TPEx bond ETFs
5. StockAnalysis (/etf/{sym}/dividend/ & /stocks/{sym}/dividend/) -> Exact Ex-Date + Pay-Date + Cash Amount for popular US ETFs & US dividend stocks

Output:
  data/dividends/dividends_feed.json
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Popular US ETFs & Dividend Stocks pre-indexed for instant autocomplete & daily feed
CURATED_US_SYMBOLS: list[tuple[str, str, str]] = [
    # (symbol, name, assetType)
    ("VOO", "Vanguard S&P 500 ETF", "etf"),
    ("SPY", "SPDR S&P 500 ETF Trust", "etf"),
    ("IVV", "iShares Core S&P 500 ETF", "etf"),
    ("QQQ", "Invesco QQQ Trust", "etf"),
    ("QQQM", "Invesco NASDAQ 100 ETF", "etf"),
    ("VTI", "Vanguard Total Stock Market ETF", "etf"),
    ("VT", "Vanguard Total World Stock ETF", "etf"),
    ("VXUS", "Vanguard Total International Stock ETF", "etf"),
    ("SCHD", "Schwab US Dividend Equity ETF", "etf"),
    ("VIG", "Vanguard Dividend Appreciation ETF", "etf"),
    ("VYM", "Vanguard High Dividend Yield ETF", "etf"),
    ("DGRO", "iShares Core Dividend Growth ETF", "etf"),
    ("HDV", "iShares Core High Dividend ETF", "etf"),
    ("NOBL", "ProShares S&P 500 Dividend Aristocrats ETF", "etf"),
    ("SDY", "SPDR S&P Dividend ETF", "etf"),
    ("DVY", "iShares Select Dividend ETF", "etf"),
    ("JEPI", "JPMorgan Equity Premium Income ETF", "etf"),
    ("JEPQ", "JPMorgan Nasdaq Equity Premium Income ETF", "etf"),
    ("QYLD", "Global X NASDAQ 100 Covered Call ETF", "etf"),
    ("XYLD", "Global X S&P 500 Covered Call ETF", "etf"),
    ("DIVO", "Amplify CWP Enhanced Dividend Income ETF", "etf"),
    ("SGOV", "iShares 0-3 Month Treasury Bond ETF", "etf"),
    ("BIL", "SPDR Bloomberg 1-3 Month T-Bill ETF", "etf"),
    ("SHY", "iShares 1-3 Year Treasury Bond ETF", "etf"),
    ("IEF", "iShares 7-10 Year Treasury Bond ETF", "etf"),
    ("TLT", "iShares 20+ Year Treasury Bond ETF", "etf"),
    ("BND", "Vanguard Total Bond Market ETF", "etf"),
    ("AGG", "iShares Core US Aggregate Bond ETF", "etf"),
    ("LQD", "iShares iBoxx $ Investment Grade Corporate Bond ETF", "etf"),
    ("BNDX", "Vanguard Total International Bond ETF", "etf"),
    ("VNQ", "Vanguard Real Estate ETF", "etf"),
    ("XLK", "Technology Select Sector SPDR Fund", "etf"),
    ("XLF", "Financial Select Sector SPDR Fund", "etf"),
    ("XLV", "Health Care Select Sector SPDR Fund", "etf"),
    ("XLE", "Energy Select Sector SPDR Fund", "etf"),
    ("XLP", "Consumer Staples Select Sector SPDR Fund", "etf"),
    ("XLU", "Utilities Select Sector SPDR Fund", "etf"),
    ("SMH", "VanEck Semiconductor ETF", "etf"),
    ("SOXX", "iShares Semiconductor ETF", "etf"),
    # Popular US Dividend / Mega-cap Stocks
    ("AAPL", "Apple Inc.", "stock"),
    ("MSFT", "Microsoft Corporation", "stock"),
    ("NVDA", "NVIDIA Corporation", "stock"),
    ("GOOGL", "Alphabet Inc.", "stock"),
    ("META", "Meta Platforms Inc.", "stock"),
    ("AVGO", "Broadcom Inc.", "stock"),
    ("TSM", "Taiwan Semiconductor ADR", "stock"),
    ("ASML", "ASML Holding N.V.", "stock"),
    ("JPM", "JPMorgan Chase & Co.", "stock"),
    ("BAC", "Bank of America Corp.", "stock"),
    ("V", "Visa Inc.", "stock"),
    ("MA", "Mastercard Inc.", "stock"),
    ("UNH", "UnitedHealth Group Inc.", "stock"),
    ("JNJ", "Johnson & Johnson", "stock"),
    ("ABBV", "AbbVie Inc.", "stock"),
    ("LLY", "Eli Lilly and Company", "stock"),
    ("MRK", "Merck & Co., Inc.", "stock"),
    ("PFE", "Pfizer Inc.", "stock"),
    ("PG", "Procter & Gamble Co.", "stock"),
    ("KO", "The Coca-Cola Company", "stock"),
    ("PEP", "PepsiCo, Inc.", "stock"),
    ("COST", "Costco Wholesale Corp.", "stock"),
    ("WMT", "Walmart Inc.", "stock"),
    ("HD", "The Home Depot, Inc.", "stock"),
    ("MCD", "McDonald's Corporation", "stock"),
    ("SBUX", "Starbucks Corporation", "stock"),
    ("NKE", "NIKE, Inc.", "stock"),
    ("O", "Realty Income Corporation", "stock"),
    ("MAIN", "Main Street Capital Corp.", "stock"),
    ("VICI", "VICI Properties Inc.", "stock"),
    ("XOM", "Exxon Mobil Corporation", "stock"),
    ("CVX", "Chevron Corporation", "stock"),
    ("MO", "Altria Group, Inc.", "stock"),
    ("PM", "Philip Morris International", "stock"),
    ("VZ", "Verizon Communications", "stock"),
    ("T", "AT&T Inc.", "stock"),
    ("TXN", "Texas Instruments Inc.", "stock"),
    ("QCOM", "QUALCOMM Incorporated", "stock"),
    ("IBM", "International Business Machines", "stock"),
    ("CSCO", "Cisco Systems, Inc.", "stock"),
]

# Top TW stocks & TPEx Bond ETFs to enrich with exact cashPayDate from Yahoo TW
PRIORITY_TW_ENRICH: list[tuple[str, str]] = [
    # Major TW Stocks
    ("2330", "TW"), ("2317", "TW"), ("2454", "TW"), ("2308", "TW"), ("2382", "TW"),
    ("2303", "TW"), ("2412", "TW"), ("2881", "TW"), ("2882", "TW"), ("2884", "TW"),
    ("2885", "TW"), ("2886", "TW"), ("2887", "TW"), ("2890", "TW"), ("2891", "TW"),
    ("2892", "TW"), ("5880", "TW"), ("2880", "TW"), ("2883", "TW"), ("5876", "TW"),
    ("1101", "TW"), ("1102", "TW"), ("1216", "TW"), ("1301", "TW"), ("1303", "TW"),
    ("2002", "TW"), ("2207", "TW"), ("2357", "TW"), ("2379", "TW"), ("2395", "TW"),
    ("2603", "TW"), ("2912", "TW"), ("3008", "TW"), ("3045", "TW"), ("3231", "TW"),
    ("3711", "TW"), ("4904", "TW"), ("4938", "TW"), ("6505", "TW"), ("6669", "TW"),
    # Popular TPEx Bond & OTC ETFs + OTC Stocks
    ("00679B", "TWO"), ("00687B", "TWO"), ("00720B", "TWO"), ("00725B", "TWO"),
    ("00740B", "TWO"), ("00751B", "TWO"), ("00761B", "TWO"), ("00772B", "TWO"),
    ("00773B", "TWO"), ("00795B", "TWO"), ("00933B", "TWO"), ("00937B", "TWO"),
    ("00948B", "TWO"), ("00953B", "TWO"), ("00959B", "TWO"), ("8069", "TWO"),
    ("6488", "TWO"), ("5347", "TWO"), ("3293", "TWO"),
]


def http_get(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_roc_date(raw: str) -> str:
    """Convert '115年11月17日', '115/12/16', '1160107', or '2026-12-10' to 'YYYY-MM-DD'."""
    if not raw:
        return ""
    s = raw.strip()
    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m_iso:
        return f"{int(m_iso.group(1)):04d}-{int(m_iso.group(2)):02d}-{int(m_iso.group(3)):02d}"
    m_roc = re.match(r"^(\d{2,3})[年/\-\.](\d{1,2})[月/\-\.](\d{1,2})", s)
    if m_roc:
        y = int(m_roc.group(1)) + 1911
        return f"{y:04d}-{int(m_roc.group(2)):02d}-{int(m_roc.group(3)):02d}"
    m_compact = re.match(r"^(\d{3})(\d{2})(\d{2})$", s)
    if m_compact:
        y = int(m_compact.group(1)) + 1911
        return f"{y:04d}-{int(m_compact.group(2)):02d}-{int(m_compact.group(3)):02d}"
    return ""


def parse_us_date(raw: str) -> str:
    """Convert 'Dec 9, 2026' or '2026-12-09' to 'YYYY-MM-DD'."""
    if not raw:
        return ""
    s = raw.strip()
    if s in ("-", "N/A", "TBD", ""):
        return ""
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def infer_tw_asset_type(code: str, name: str = "") -> str:
    c = code.strip().upper()
    if c.startswith("00") or "ETF" in name.upper():
        return "etf"
    return "stock"


def fetch_tw_symbols() -> dict[str, dict[str, str]]:
    """Return dict keyed by TW code -> {m, s, n, t, ex}."""
    symbols: dict[str, dict[str, str]] = {}
    # 1. TWSE listed stocks & ETFs
    try:
        rows = json.loads(http_get("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=15))
        for r in rows:
            code = (r.get("Code") or "").strip()
            name = (r.get("Name") or "").strip()
            if not code or not name:
                continue
            # Keep common stocks (4 digits) and ETFs (00xxx...)
            if code.startswith("00") or (len(code) == 4 and code.isdigit()):
                symbols[code] = {
                    "m": "TW",
                    "s": code,
                    "n": name,
                    "t": infer_tw_asset_type(code, name),
                    "ex": "TWSE",
                }
    except Exception as e:
        print(f"[WARN] TWSE STOCK_DAY_ALL failed: {e}", file=sys.stderr)

    # 2. TPEx OTC stocks & Bond ETFs
    try:
        data = json.loads(http_get("https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?response=json", timeout=15))
        for tbl in data.get("tables", []):
            for row in tbl.get("data", []):
                if len(row) < 2:
                    continue
                code = str(row[0]).strip()
                name = str(row[1]).strip()
                if not code or not name:
                    continue
                if code.startswith("00") or (len(code) == 4 and code.isdigit()):
                    if code not in symbols:
                        symbols[code] = {
                            "m": "TW",
                            "s": code,
                            "n": name,
                            "t": infer_tw_asset_type(code, name),
                            "ex": "TPEx",
                        }
    except Exception as e:
        print(f"[WARN] TPEx dailyQuotes failed: {e}", file=sys.stderr)

    return symbols


def fetch_twse_etf_dividends(cutoff_date: str) -> list[dict[str, Any]]:
    """Fetch all TWSE ETF dividend events with exact Ex-Date and Pay-Date."""
    today = dt.date.today()
    start_str = f"{today.year - 1}0101"
    end_str = f"{today.year + 1}1231"
    url = f"https://www.twse.com.tw/rwd/zh/ETF/etfDiv?stkNo=&startDate={start_str}&endDate={end_str}&response=json"
    events: list[dict[str, Any]] = []
    try:
        data = json.loads(http_get(url, timeout=20))
        for row in data.get("data", []):
            if len(row) < 6:
                continue
            code = str(row[0] or "").strip()
            name = str(row[1] or "").strip()
            ex_date = parse_roc_date(str(row[2] or ""))
            pay_date = parse_roc_date(str(row[4] or ""))
            amt_raw = str(row[5] or "").replace(",", "").strip()
            try:
                amt = float(amt_raw)
            except ValueError:
                amt = 0.0
            if not code or not ex_date or amt <= 0:
                continue
            if ex_date < cutoff_date and (not pay_date or pay_date < cutoff_date):
                continue
            events.append({
                "m": "TW",
                "s": code,
                "n": name,
                "t": "etf",
                "c": "TWD",
                "exDate": ex_date,
                "payDate": pay_date,
                "amount": round(amt, 6),
                "src": "twse_etf",
            })
    except Exception as e:
        print(f"[WARN] TWSE etfDiv failed: {e}", file=sys.stderr)
    return events


def fetch_tw_preannouncements() -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Fetch TWSE TWT48U + TPEx prePost upcoming ex-dividend items."""
    events: list[dict[str, Any]] = []
    to_enrich: list[tuple[str, str]] = []

    # 1. TWSE TWT48U
    try:
        data = json.loads(http_get("https://www.twse.com.tw/rwd/zh/exRight/TWT48U?response=json", timeout=15))
        for row in data.get("data", []):
            if len(row) < 8:
                continue
            ex_date = parse_roc_date(str(row[0] or ""))
            code = str(row[1] or "").strip()
            name = str(row[2] or "").strip()
            cash_raw = re.sub(r"<[^>]+>", "", str(row[7] or "")).replace(",", "").strip()
            try:
                amt = float(cash_raw)
            except ValueError:
                amt = 0.0
            if not code or not ex_date or amt <= 0:
                continue
            asset_type = infer_tw_asset_type(code, name)
            events.append({
                "m": "TW",
                "s": code,
                "n": name,
                "t": asset_type,
                "c": "TWD",
                "exDate": ex_date,
                "payDate": "",
                "amount": round(amt, 6),
                "src": "twse_pre",
            })
            to_enrich.append((code, "TW"))
    except Exception as e:
        print(f"[WARN] TWSE TWT48U failed: {e}", file=sys.stderr)

    # 2. TPEx prePost
    try:
        data = json.loads(http_get("https://www.tpex.org.tw/www/zh-tw/bulletin/prePost?response=json", timeout=15))
        for tbl in data.get("tables", []):
            for row in tbl.get("data", []):
                if len(row) < 8:
                    continue
                ex_date = parse_roc_date(str(row[0] or ""))
                code = str(row[1] or "").strip()
                name = str(row[2] or "").strip()
                cash_raw = str(row[7] or "").replace(",", "").strip()
                try:
                    amt = float(cash_raw)
                except ValueError:
                    amt = 0.0
                if not code or not ex_date or amt <= 0:
                    continue
                asset_type = infer_tw_asset_type(code, name)
                events.append({
                    "m": "TW",
                    "s": code,
                    "n": name,
                    "t": asset_type,
                    "c": "TWD",
                    "exDate": ex_date,
                    "payDate": "",
                    "amount": round(amt, 6),
                    "src": "tpex_pre",
                })
                to_enrich.append((code, "TWO"))
    except Exception as e:
        print(f"[WARN] TPEx prePost failed: {e}", file=sys.stderr)

    return events, to_enrich


def fetch_yahoo_tw_dividend(code: str, suffix: str, cutoff_date: str, name_hint: str = "") -> list[dict[str, Any]]:
    """Parse exact exDate + cashPayDate + cash amount from Yahoo Taiwan Stock dividend page."""
    url = f"https://tw.stock.yahoo.com/quote/{code}.{suffix}/dividend"
    results: list[dict[str, Any]] = []
    try:
        html = http_get(url, timeout=10)
        if not name_hint:
            m_title = re.search(r"<title>([^<(]+)\(", html)
            if m_title:
                name_hint = m_title.group(1).strip()
        for m in re.finditer(r'"exDividend":\{([^\}]+)\}', html):
            obj_str = "{" + m.group(1) + "}"
            try:
                obj = json.loads(obj_str)
            except Exception:
                continue
            raw_date = str(obj.get("date") or "")
            raw_pay = str(obj.get("cashPayDate") or "")
            raw_cash = str(obj.get("cash") or "").replace(",", "").strip()
            ex_date = parse_roc_date(raw_date)
            pay_date = parse_roc_date(raw_pay)
            try:
                amt = float(raw_cash)
            except ValueError:
                amt = 0.0
            if not ex_date or amt <= 0:
                continue
            if ex_date < cutoff_date and (not pay_date or pay_date < cutoff_date):
                continue
            results.append({
                "m": "TW",
                "s": code,
                "n": name_hint,
                "t": infer_tw_asset_type(code, name_hint),
                "c": "TWD",
                "exDate": ex_date,
                "payDate": pay_date,
                "amount": round(amt, 6),
                "src": "yahoo_tw",
            })
    except Exception:
        pass
    return results


def fetch_us_stockanalysis_dividend(symbol: str, name: str, asset_type: str, cutoff_date: str) -> list[dict[str, Any]]:
    """Fetch exact Ex-Dividend Date, Cash Amount, and Pay Date for a US ETF or Stock."""
    kind = "etf" if asset_type == "etf" else "stocks"
    url = f"https://stockanalysis.com/{kind}/{symbol.lower()}/dividend/"
    results: list[dict[str, Any]] = []
    try:
        html = http_get(url, timeout=10)
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
        for tr in rows[1:16]:
            cells = [
                re.sub(r"<[^>]+>", "", td).strip()
                for td in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)
            ]
            if len(cells) < 2:
                continue
            ex_date = parse_us_date(cells[0])
            amt_str = re.sub(r"[^0-9\.]", "", cells[1])
            pay_date = ""
            if len(cells) >= 4:
                pay_date = parse_us_date(cells[3])
            elif len(cells) == 3:
                pay_date = parse_us_date(cells[2])
            try:
                amt = float(amt_str)
            except ValueError:
                amt = 0.0
            if not ex_date or amt <= 0:
                continue
            if ex_date < cutoff_date and (not pay_date or pay_date < cutoff_date):
                continue
            results.append({
                "m": "US",
                "s": symbol.upper(),
                "n": name,
                "t": asset_type,
                "c": "USD",
                "exDate": ex_date,
                "payDate": pay_date,
                "amount": round(amt, 6),
                "src": "sa_us",
            })
    except Exception:
        pass
    return results


def merge_events(all_events: list[dict[str, Any]], symbols_map: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """Deduplicate by (market, symbol, exDate), preferring entries that have a non-empty payDate."""
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for ev in all_events:
        key = (ev["m"], ev["s"], ev["exDate"])
        sym_meta = symbols_map.get(f"{ev['m']}:{ev['s']}")
        if sym_meta:
            if not ev.get("n"):
                ev["n"] = sym_meta["n"]
            ev["t"] = sym_meta["t"]
        prev = merged.get(key)
        if prev is None:
            merged[key] = ev
        else:
            # Prefer record with payDate populated
            if not prev.get("payDate") and ev.get("payDate"):
                merged[key] = ev
            elif ev.get("src") == "twse_etf":
                merged[key] = ev
    out = list(merged.values())
    out.sort(key=lambda x: (x.get("payDate") or x.get("exDate") or "", x["m"], x["s"]), reverse=True)
    return out


def main() -> int:
    today = dt.date.today()
    cutoff_date = (today - dt.timedelta(days=120)).strftime("%Y-%m-%d")

    print("[1/5] Fetching TWSE & TPEx symbol directories...")
    tw_symbols = fetch_tw_symbols()
    symbols_map: dict[str, dict[str, str]] = {}
    for code, meta in tw_symbols.items():
        symbols_map[f"TW:{code}"] = meta
    for sym, name, atype in CURATED_US_SYMBOLS:
        symbols_map[f"US:{sym}"] = {
            "m": "US",
            "s": sym,
            "n": name,
            "t": atype,
            "ex": "US",
        }
    print(f"      Indexed {len(symbols_map)} TW & US symbols.")

    print("[2/5] Fetching TWSE ETF official dividend schedule...")
    tw_etf_events = fetch_twse_etf_dividends(cutoff_date)
    print(f"      Got {len(tw_etf_events)} TWSE ETF dividend events.")

    print("[3/5] Fetching TWSE & TPEx upcoming ex-dividend pre-announcements...")
    pre_events, pre_enrich = fetch_tw_preannouncements()
    print(f"      Got {len(pre_events)} upcoming pre-announced TW events.")

    # Combine priority TW enrich targets + pre-announced stocks/OTC ETFs without payDate
    tw_targets: dict[str, str] = {}
    for code, suf in PRIORITY_TW_ENRICH:
        tw_targets[code] = suf
    for code, suf in pre_enrich:
        if code not in tw_targets:
            tw_targets[code] = suf

    print(f"[4/5] Enriching {len(tw_targets)} TW stocks & TPEx ETFs with exact cashPayDate...")
    yahoo_tw_events: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [
            pool.submit(
                fetch_yahoo_tw_dividend,
                code,
                suf,
                cutoff_date,
                symbols_map.get(f"TW:{code}", {}).get("n", ""),
            )
            for code, suf in tw_targets.items()
        ]
        for f in concurrent.futures.as_completed(futs):
            yahoo_tw_events.extend(f.result())
    print(f"      Got {len(yahoo_tw_events)} enriched TW events with Pay-Date.")

    print(f"[5/5] Fetching {len(CURATED_US_SYMBOLS)} US ETF & US Stock dividend schedules...")
    us_events: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(fetch_us_stockanalysis_dividend, sym, name, atype, cutoff_date)
            for sym, name, atype in CURATED_US_SYMBOLS
        ]
        for f in concurrent.futures.as_completed(futs):
            us_events.extend(f.result())
    print(f"      Got {len(us_events)} US dividend events.")

    final_events = merge_events(tw_etf_events + pre_events + yahoo_tw_events + us_events, symbols_map)
    symbols_list = sorted(symbols_map.values(), key=lambda x: (0 if x["m"] == "TW" else 1, x["s"]))

    payload = {
        "version": 1,
        "updatedAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "symbolCount": len(symbols_list),
        "eventCount": len(final_events),
        "symbols": symbols_list,
        "events": final_events,
    }

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(repo_root, "data", "dividends")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "dividends_feed.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = os.path.getsize(out_path) / 1024.0
    print(f"[DONE] Wrote {out_path} ({size_kb:.1f} KB, {len(symbols_list)} symbols, {len(final_events)} events)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
