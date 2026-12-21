import json
import math
from datetime import datetime, timezone
import yfinance as yf
import pandas as pd

# Otomatik güncellenecek ana izleme listesi
TICKERS = [
    ("NVDA", "NASDAQ"),
    ("AAPL", "NASDAQ"),
    ("MSFT", "NASDAQ"),
    ("AVGO", "NASDAQ"),
    ("ORCL", "NASDAQ"),
    ("CRWV", "NASDAQ"),
    ("ASTS", "NASDAQ"),
    ("PLTR", "NASDAQ"),
    ("EREGL.IS", "BIST"),
    ("ASELS.IS", "BIST"),
    ("THYAO.IS", "BIST"),
    ("TUPRS.IS", "BIST"),
]

# Canlı kıyaslama (benchmark) enstrümanları
BENCHMARKS = [
    ("^GSPC", "S&P 500", "index"),
    ("^IXIC", "NASDAQ", "index"),
    ("GC=F", "Altın (USD)", "commodity"),
    ("^TNX", "ABD 10Y Tahvil", "yield"),
    ("USDTRY=X", "USD/TRY", "fx"),
]

def safe_num(val, decimals=2):
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    try:
        return round(float(val), decimals)
    except Exception:
        return None

def extract_row(df, candidates):
    if df is None or df.empty:
        return []
    idx_map = {str(i).strip().lower(): i for i in df.index}
    matched = None
    for c in candidates:
        if c.lower() in idx_map:
            matched = idx_map[c.lower()]
            break
    if matched is None:
        return []
    cols = list(df.columns)[::-1]
    return [safe_num(df.loc[matched, col], 2) for col in cols]

def extract_labels(df, quarterly=False):
    if df is None or df.empty:
        return []
    cols = list(df.columns)[::-1]
    labels = []
    for c in cols:
        try:
            dt = pd.to_datetime(c)
            if quarterly:
                q = (dt.month - 1) // 3 + 1
                labels.append(f"{str(dt.year)[2:]}Ç{q}")
            else:
                labels.append(str(dt.year))
        except Exception:
            labels.append(str(c)[:10])
    return labels

def build_statement_pack(inc, bs, cf, quarterly=False):
    return {
        "income": {
            "labels": extract_labels(inc, quarterly),
            "revenue": extract_row(inc, ["Total Revenue", "Operating Revenue"]),
            "grossProfit": extract_row(inc, ["Gross Profit"]),
            "operatingIncome": extract_row(inc, ["Operating Income", "EBIT"]),
            "ebitda": extract_row(inc, ["EBITDA", "Normalized EBITDA"]),
            "netIncome": extract_row(inc, ["Net Income", "Net Income Common Stockholders"]),
            "rd": extract_row(inc, ["Research And Development", "Research Development"]),
            "interestExpense": extract_row(inc, ["Interest Expense", "Interest Expense Non Operating"]),
            "da": extract_row(inc, ["Reconciled Depreciation", "Depreciation And Amortization In Income Statement"]),
            "eps": extract_row(inc, ["Diluted EPS", "Basic EPS"]),
        },
        "balance": {
            "labels": extract_labels(bs, quarterly),
            "cash": extract_row(bs, ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"]),
            "currentAssets": extract_row(bs, ["Current Assets"]),
            "ppe": extract_row(bs, ["Net PPE", "Gross PPE", "Properties"]),
            "totalAssets": extract_row(bs, ["Total Assets"]),
            "currentLiabilities": extract_row(bs, ["Current Liabilities"]),
            "totalDebt": extract_row(bs, ["Total Debt", "Long Term Debt And Capital Lease Obligation"]),
            "longTermDebt": extract_row(bs, ["Long Term Debt"]),
            "netDebt": extract_row(bs, ["Net Debt"]),
            "totalLiabilities": extract_row(bs, ["Total Liabilities Net Minority Interest"]),
            "equity": extract_row(bs, ["Stockholders Equity", "Total Equity Gross Minority Interest"]),
            "shares": extract_row(bs, ["Ordinary Shares Number", "Share Issued"]),
        },
        "cashflow": {
            "labels": extract_labels(cf, quarterly),
            "operatingCF": extract_row(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]),
            "capex": extract_row(cf, ["Capital Expenditure", "Purchase Of PPE"]),
            "freeCF": extract_row(cf, ["Free Cash Flow"]),
            "dividends": extract_row(cf, ["Cash Dividends Paid", "Common Stock Dividend Paid"]),
            "buybacks": extract_row(cf, ["Repurchase Of Capital Stock", "Common Stock Payments"]),
            "da": extract_row(cf, ["Depreciation And Amortization", "Depreciation"]),
        }
    }

def fetch_benchmark(symbol, name, kind):
    t = yf.Ticker(symbol)
    hist = t.history(period="1y", interval="1d")
    if hist is None or hist.empty:
        return None
    closes = hist["Close"].dropna()
    if closes.empty:
        return None
    last_val = safe_num(closes.iloc[-1], 2)
    first_val = safe_num(closes.iloc[0], 2)
    # Tahvil için direkt yıllık getiri oranını (ör: 4.35%) kullan, diğerleri için 1Y % değişim
    if kind == "yield":
        ret_1y = last_val
    else:
        ret_1y = safe_num(((last_val - first_val) / first_val) * 100, 2) if (first_val and first_val > 0) else 0
    return {
        "symbol": symbol,
        "name": name,
        "kind": kind,
        "price": last_val,
        "return1YPct": ret_1y,
    }

def fetch_stock(symbol, market):
    t = yf.Ticker(symbol)
    info = t.info or {}

    hist = t.history(period="2y", interval="1d")
    price_history = []
    if hist is not None and not hist.empty:
        for dt, row in hist.iterrows():
            vol = row.get("Volume", 0)
            price_history.append({
                "date": dt.strftime("%Y-%m-%d"),
                "open": safe_num(row.get("Open"), 2),
                "high": safe_num(row.get("High"), 2),
                "low": safe_num(row.get("Low"), 2),
                "close": safe_num(row.get("Close"), 2),
                "volume": int(vol) if (vol is not None and not math.isnan(vol)) else 0
            })

    cur_price = safe_num(info.get("currentPrice") or info.get("regularMarketPrice") or (price_history[-1]["close"] if price_history else None))
    prev_close = safe_num(info.get("previousClose") or (price_history[-2]["close"] if len(price_history) > 1 else None))
    change_pct = safe_num(((cur_price - prev_close) / prev_close) * 100, 2) if (cur_price and prev_close) else None

    return {
        "symbol": symbol.replace(".IS", ""),
        "yfSymbol": symbol,
        "name": info.get("shortName") or info.get("longName") or symbol,
        "market": market,
        "currency": info.get("currency") or ("TRY" if market == "BIST" else "USD"),
        "price": cur_price,
        "changePct": change_pct,
        "pe": safe_num(info.get("trailingPE")),
        "forwardPe": safe_num(info.get("forwardPE")),
        "evEbitda": safe_num(info.get("enterpriseToEbitda")),
        "pb": safe_num(info.get("priceToBook")),
        "revenueGrowthPct": safe_num(info.get("revenueGrowth") * 100) if info.get("revenueGrowth") is not None else None,
        "operatingMarginPct": safe_num(info.get("operatingMargins") * 100) if info.get("operatingMargins") is not None else None,
        "profitMarginPct": safe_num(info.get("profitMargins") * 100) if info.get("profitMargins") is not None else None,
        "roePct": safe_num(info.get("returnOnEquity") * 100) if info.get("returnOnEquity") is not None else None,
        "debtToEquity": safe_num(info.get("debtToEquity")),
        "dividendYield": safe_num(info.get("dividendYield") * 100) if info.get("dividendYield") is not None else None,
        "payoutRatio": safe_num(info.get("payoutRatio") * 100) if info.get("payoutRatio") is not None else None,
        "fiftyTwoWeekHigh": safe_num(info.get("fiftyTwoWeekHigh")),
        "fiftyTwoWeekLow": safe_num(info.get("fiftyTwoWeekLow")),
        "annual": build_statement_pack(t.income_stmt, t.balance_sheet, t.cashflow, quarterly=False),
        "quarterly": build_statement_pack(t.quarterly_income_stmt, t.quarterly_balance_sheet, t.quarterly_cashflow, quarterly=True),
        "priceHistory": price_history[-260:],
    }

def main():
    stocks = []
    for sym, mkt in TICKERS:
        print(f"Hisse çekiliyor: {sym} ({mkt})...")
        try:
            stocks.append(fetch_stock(sym, mkt))
        except Exception as e:
            print(f"Hata ({sym}): {e}")

    benchmarks = []
    for sym, name, kind in BENCHMARKS:
        print(f"Benchmark çekiliyor: {name} ({sym})...")
        try:
            b = fetch_benchmark(sym, name, kind)
            if b:
                benchmarks.append(b)
        except Exception as e:
            print(f"Benchmark hata ({sym}): {e}")

    payload = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "stocks": stocks,
        "benchmarks": benchmarks,
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Tamamlandı: {len(stocks)} hisse, {len(benchmarks)} benchmark data.json içine yazıldı.")

if __name__ == "__main__":
    main()
