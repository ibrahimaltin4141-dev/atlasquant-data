import csv
import io
import json
import urllib.request
from datetime import datetime, timezone
import yfinance as yf

STOCKS = [
    ("NVDA", "NVDA", "US"),
    ("ORCL", "ORCL", "US"),
    ("CRWV", "CRWV", "US"),
    ("ASTS", "ASTS", "US"),
    ("AVGO", "AVGO", "US"),
    ("MSFT", "MSFT", "US"),
    ("AAPL", "AAPL", "US"),
    ("TSLA", "TSLA", "US"),
    ("EREGL", "EREGL.IS", "BIST"),
    ("THYAO", "THYAO.IS", "BIST"),
    ("TUPRS", "TUPRS.IS", "BIST"),
    ("ASELS", "ASELS.IS", "BIST"),
]

BENCHMARKS = [
    ("^GSPC", "S&P 500"),
    ("^IXIC", "NASDAQ"),
    ("GC=F", "Altın"),
    ("^TNX", "ABD 10Y"),
    ("USDTRY=X", "USD/TRY"),
]

def safe_float(val, mult=1.0):
    try:
        if val is None or val != val:
            return None
        return round(float(val) * mult, 2)
    except Exception:
        return None

def get_row(df, keys):
    if df is None or df.empty:
        return []
    for k in keys:
        if k in df.index:
            return [None if (v is None or v != v) else float(v) for v in df.loc[k].tolist()][::-1]
    return []

def get_labels(df):
    if df is None or df.empty:
        return []
    return [str(c)[:10] for c in df.columns.tolist()][::-1]

def extract_pack(inc, bs, cf):
    return {
        "income": {
            "labels": get_labels(inc),
            "revenue": get_row(inc, ["Total Revenue", "Operating Revenue"]),
            "grossProfit": get_row(inc, ["Gross Profit"]),
            "operatingIncome": get_row(inc, ["Operating Income", "EBIT"]),
            "ebitda": get_row(inc, ["EBITDA", "Normalized EBITDA"]),
            "netIncome": get_row(inc, ["Net Income", "Net Income Common Stockholders"]),
            "rd": get_row(inc, ["Research And Development"]),
            "da": get_row(inc, ["Reconciled Depreciation", "Depreciation And Amortization In Income Statement"]),
            "interestExpense": get_row(inc, ["Interest Expense"]),
            "eps": get_row(inc, ["Diluted EPS", "Basic EPS"]),
        },
        "balance": {
            "labels": get_labels(bs),
            "cash": get_row(bs, ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"]),
            "totalDebt": get_row(bs, ["Total Debt"]),
            "longTermDebt": get_row(bs, ["Long Term Debt"]),
            "netDebt": get_row(bs, ["Net Debt"]),
            "equity": get_row(bs, ["Stockholders Equity", "Total Equity Gross Minority Interest"]),
            "ppe": get_row(bs, ["Net PPE"]),
            "totalAssets": get_row(bs, ["Total Assets"]),
            "currentAssets": get_row(bs, ["Current Assets"]),
            "currentLiabilities": get_row(bs, ["Current Liabilities"]),
            "shares": get_row(bs, ["Ordinary Shares Number", "Share Issued"]),
        },
        "cashflow": {
            "labels": get_labels(cf),
            "operatingCF": get_row(cf, ["Operating Cash Flow"]),
            "freeCF": get_row(cf, ["Free Cash Flow"]),
            "capex": get_row(cf, ["Capital Expenditure"]),
            "dividends": get_row(cf, ["Cash Dividends Paid"]),
            "buybacks": get_row(cf, ["Repurchase Of Capital Stock"]),
            "da": get_row(cf, ["Depreciation And Amortization"]),
        },
    }

def fetch_fred_series(series_id):
    """API anahtarı gerektirmeden FRED CSV verisini çeker."""
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8")
        rows = list(csv.reader(io.StringIO(text)))
        valid = [(r[0], float(r[1])) for r in rows[1:] if len(r) >= 2 and r[1] not in ("", ".")]
        return valid
    except Exception as e:
        print(f"FRED {series_id} hatası: {e}")
        return []

def fetch_macro():
    fed = fetch_fred_series("FEDFUNDS")
    cpi = fetch_fred_series("CPIAUCSL")
    core_cpi = fetch_fred_series("CPILFESL")
    ppi = fetch_fred_series("PPIACO")

    def yoy(series):
        if len(series) < 13:
            return None, None
        last_date, last_val = series[-1]
        prev_val = series[-13][1]
        if prev_val == 0:
            return None, last_date
        return round(((last_val - prev_val) / prev_val) * 100, 2), last_date

    cpi_yoy, cpi_date = yoy(cpi)
    core_cpi_yoy, _ = yoy(core_cpi)
    ppi_yoy, ppi_date = yoy(ppi)

    return {
        "source": "FRED (Otomatik)",
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "fedFundsRate": round(fed[-1][1], 2) if fed else None,
        "fedDate": fed[-1][0] if fed else None,
        "cpiYoY": cpi_yoy,
        "coreCpiYoY": core_cpi_yoy,
        "cpiDate": cpi_date,
        "ppiYoY": ppi_yoy,
        "ppiDate": ppi_date,
    }

def fetch_benchmarks():
    out = []
    for sym, name in BENCHMARKS:
        try:
            t = yf.Ticker(sym)
            hist = t.history(period="1y")
            if hist.empty:
                continue
            last_price = float(hist["Close"].iloc[-1])
            first_price = float(hist["Close"].iloc[0])
            ret_1y = ((last_price - first_price) / first_price) * 100 if first_price else 0
            out.append({
                "symbol": sym,
                "name": name,
                "price": round(last_price, 2),
                "return1YPct": round(last_price, 2) if sym == "^TNX" else round(ret_1y, 2),
            })
        except Exception as e:
            print(f"Benchmark {sym} hatası: {e}")
    return out

def main():
    stocks_out = []
    for sym, yf_sym, market in STOCKS:
        try:
            t = yf.Ticker(yf_sym)
            info = t.info or {}
            hist = t.history(period="1y")
            price = safe_float(info.get("currentPrice") or (hist["Close"].iloc[-1] if not hist.empty else None))
            prev = safe_float(info.get("previousClose") or (hist["Close"].iloc[-2] if len(hist) >= 2 else None))
            chg = round(((price - prev) / prev) * 100, 2) if (price and prev) else None

            price_history = []
            if not hist.empty:
                for dt, row in hist.iterrows():
                    price_history.append({
                        "date": str(dt)[:10],
                        "open": safe_float(row["Open"]),
                        "high": safe_float(row["High"]),
                        "low": safe_float(row["Low"]),
                        "close": safe_float(row["Close"]),
                    })

            stocks_out.append({
                "symbol": sym,
                "yfSymbol": yf_sym,
                "market": market,
                "currency": info.get("currency") or ("TRY" if market == "BIST" else "USD"),
                "price": price,
                "changePct": chg,
                "pe": safe_float(info.get("trailingPE")),
                "forwardPe": safe_float(info.get("forwardPE")),
                "evEbitda": safe_float(info.get("enterpriseToEbitda")),
                "pb": safe_float(info.get("priceToBook")),
                "roePct": safe_float(info.get("returnOnEquity"), 100),
                "operatingMarginPct": safe_float(info.get("operatingMargins"), 100),
                "debtToEquity": safe_float(info.get("debtToEquity")),
                "revenueGrowthPct": safe_float(info.get("revenueGrowth"), 100),
                "dividendYield": safe_float(info.get("dividendYield"), 100),
                "payoutRatio": safe_float(info.get("payoutRatio"), 100),
                "annual": extract_pack(t.financials, t.balance_sheet, t.cashflow),
                "quarterly": extract_pack(t.quarterly_financials, t.quarterly_balance_sheet, t.quarterly_cashflow),
                "priceHistory": price_history,
            })
            print(f"OK: {yf_sym}")
        except Exception as e:
            print(f"Hata ({yf_sym}): {e}")

    payload = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "macro": fetch_macro(),
        "benchmarks": fetch_benchmarks(),
        "stocks": stocks_out,
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    print("data.json güncellendi.")

if __name__ == "__main__":
    main()
