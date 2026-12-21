import json
import math
from datetime import datetime, timezone
import yfinance as yf
import pandas as pd

# Otomatik güncellenecek ana izleme listesi (istediğin hisseleri ekleyip çıkarabilirsin)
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

def safe_num(val, decimals=2):
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    try:
        return round(float(val), decimals)
    except Exception:
        return None

def extract_row(df, candidates):
    """Yahoo Finance DataFrame'inden olası satır isimlerinden ilk bulunanı döndürür."""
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
    cols = list(df.columns)[::-1]  # Eskiden yeniye sırala
    out = []
    for col in cols:
        v = df.loc[matched, col]
        out.append(safe_num(v, 2))
    return out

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
    labels_inc = extract_labels(inc, quarterly)
    labels_bs = extract_labels(bs, quarterly)
    labels_cf = extract_labels(cf, quarterly)
    return {
        "income": {
            "labels": labels_inc,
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
            "labels": labels_bs,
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
            "labels": labels_cf,
            "operatingCF": extract_row(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"]),
            "capex": extract_row(cf, ["Capital Expenditure", "Purchase Of PPE"]),
            "freeCF": extract_row(cf, ["Free Cash Flow"]),
            "dividends": extract_row(cf, ["Cash Dividends Paid", "Common Stock Dividend Paid"]),
            "buybacks": extract_row(cf, ["Repurchase Of Capital Stock", "Common Stock Payments"]),
            "da": extract_row(cf, ["Depreciation And Amortization", "Depreciation"]),
        }
    }

def fetch_stock(symbol, market):
    t = yf.Ticker(symbol)
    info = t.info or {}

    hist = t.history(period="2y", interval="1d")
    price_history = []
    if hist is not None and not hist.empty:
        for dt, row in hist.iterrows():
            price_history.append({
                "date": dt.strftime("%Y-%m-%d"),
                "open": safe_num(row.get("Open"), 2),
                "high": safe_num(row.get("High"), 2),
                "low": safe_num(row.get("Low"), 2),
                "close": safe_num(row.get("Close"), 2),
                "volume": int(row.get("Volume", 0)) if not math.isnan(row.get("Volume", 0)) else 0
            })

    cur_price = safe_num(info.get("currentPrice") or info.get("regularMarketPrice") or (price_history[-1]["close"] if price_history else None))
    prev_close = safe_num(info.get("previousClose") or (price_history[-2]["close"] if len(price_history) > 1 else None))
    change_pct = safe_num(((cur_price - prev_close) / prev_close) * 100, 2) if (cur_price and prev_close) else None

    annual_pack = build_statement_pack(t.income_stmt, t.balance_sheet, t.cashflow, quarterly=False)
    quarterly_pack = build_statement_pack(t.quarterly_income_stmt, t.quarterly_balance_sheet, t.quarterly_cashflow, quarterly=True)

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
        "annual": annual_pack,
        "quarterly": quarterly_pack,
        "priceHistory": price_history[-260:],  # Son ~1 yıllık günlük OHLCV
    }

def main():
    stocks = []
    for sym, mkt in TICKERS:
        print(f"Çekiliyor: {sym} ({mkt})...")
        try:
            stocks.append(fetch_stock(sym, mkt))
        except Exception as e:
            print(f"Hata ({sym}): {e}")

    payload = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "stocks": stocks
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Tamamlandı: {len(stocks)} hisse data.json içine yazıldı.")

if __name__ == "__main__":
    main()
