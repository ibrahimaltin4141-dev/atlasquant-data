import json
from datetime import datetime, timezone
import yfinance as yf

# Takip edilen hisseler (BIST hisseleri için sonuna .IS eklenir)
TICKERS = [
    {"symbol": "NVDA", "display": "NVDA", "market": "US", "sector": "Yarı İletken"},
    {"symbol": "CRWV", "display": "CRWV", "market": "US", "sector": "Yapay Zeka Bulut"},
    {"symbol": "AVGO", "display": "AVGO", "market": "US", "sector": "Yarı İletken"},
    {"symbol": "ASTS", "display": "ASTS", "market": "US", "sector": "Uydu / Telekom"},
    {"symbol": "ASELS.IS", "display": "ASELS", "market": "BIST", "sector": "Savunma"},
    {"symbol": "THYAO.IS", "display": "THYAO", "market": "BIST", "sector": "Havacılık"},
]


def safe_num(value, default=None):
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def calculate_score(metrics):
    """0-100 arası basit karar destek skoru."""
    score = 50.0

    pe = metrics.get("pe")
    if pe is not None and pe > 0:
        if pe < 15:
            score += 15
        elif pe < 25:
            score += 8
        elif pe > 50:
            score -= 10

    rev_growth = metrics.get("revenueGrowthPct")
    if rev_growth is not None:
        if rev_growth >= 25:
            score += 15
        elif rev_growth >= 10:
            score += 8
        elif rev_growth < 0:
            score -= 12

    op_margin = metrics.get("operatingMarginPct")
    if op_margin is not None:
        if op_margin >= 25:
            score += 12
        elif op_margin >= 12:
            score += 6
        elif op_margin < 0:
            score -= 12

    debt_to_equity = metrics.get("debtToEquity")
    if debt_to_equity is not None:
        if debt_to_equity < 50:
            score += 8
        elif debt_to_equity > 150:
            score -= 10

    score = max(0, min(100, round(score)))

    if score >= 75:
        signal = "AL"
    elif score >= 60:
        signal = "İZLE"
    elif score >= 45:
        signal = "TUT"
    else:
        signal = "SAT"

    return score, signal


def fetch_stock(item):
    ticker = yf.Ticker(item["symbol"])
    info = ticker.info or {}

    price = safe_num(info.get("currentPrice") or info.get("regularMarketPrice"))
    market_cap = safe_num(info.get("marketCap"))
    pe = safe_num(info.get("trailingPE") or info.get("forwardPE"))
    ev_ebitda = safe_num(info.get("enterpriseToEbitda"))
    rev_growth = safe_num(info.get("revenueGrowth"))
    op_margin = safe_num(info.get("operatingMargins"))
    fcf = safe_num(info.get("freeCashflow"))
    debt_to_equity = safe_num(info.get("debtToEquity"))

    metrics = {
        "symbol": item["display"],
        "yfSymbol": item["symbol"],
        "name": info.get("shortName") or item["display"],
        "market": item["market"],
        "sector": item["sector"],
        "currency": info.get("currency") or ("TRY" if item["market"] == "BIST" else "USD"),
        "price": round(price, 2) if price is not None else None,
        "marketCap": market_cap,
        "pe": round(pe, 2) if pe is not None else None,
        "evEbitda": round(ev_ebitda, 2) if ev_ebitda is not None else None,
        "revenueGrowthPct": round(rev_growth * 100, 2) if rev_growth is not None else None,
        "operatingMarginPct": round(op_margin * 100, 2) if op_margin is not None else None,
        "freeCashFlow": fcf,
        "debtToEquity": round(debt_to_equity, 2) if debt_to_equity is not None else None,
    }

    score, signal = calculate_score(metrics)
    metrics["score"] = score
    metrics["signal"] = signal
    return metrics


def main():
    results = []
    for item in TICKERS:
        try:
            print(f"Çekiliyor: {item['symbol']}...")
            results.append(fetch_stock(item))
        except Exception as exc:
            print(f"Hata ({item['symbol']}): {exc}")

    payload = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "source": "yfinance",
        "stocks": results,
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Tamamlandı! {len(results)} hisse data.json dosyasına yazıldı.")


if __name__ == "__main__":
    main()
