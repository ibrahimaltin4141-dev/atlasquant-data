import json
import csv
import io
import time
import urllib.request
from datetime import datetime, timezone
import yfinance as yf

# Takip edilen hisseler
STOCKS = [
    # ABD Hisseleri (Temel finansallar SEC EDGAR + Fiyatlar yfinance)
    {"symbol": "NVDA", "yfSymbol": "NVDA", "market": "US"},
    {"symbol": "ORCL", "yfSymbol": "ORCL", "market": "US"},
    {"symbol": "CRWV", "yfSymbol": "CRWV", "market": "US"},
    {"symbol": "ASTS", "yfSymbol": "ASTS", "market": "US"},
    {"symbol": "AVGO", "yfSymbol": "AVGO", "market": "US"},
    {"symbol": "MSFT", "yfSymbol": "MSFT", "market": "US"},
    {"symbol": "AAPL", "yfSymbol": "AAPL", "market": "US"},
    {"symbol": "TSLA", "yfSymbol": "TSLA", "market": "US"},
    # BIST Hisseleri (yfinance)
    {"symbol": "EREGL", "yfSymbol": "EREGL.IS", "market": "BIST"},
    {"symbol": "THYAO", "yfSymbol": "THYAO.IS", "market": "BIST"},
    {"symbol": "TUPRS", "yfSymbol": "TUPRS.IS", "market": "BIST"},
    {"symbol": "ASELS", "yfSymbol": "ASELS.IS", "market": "BIST"},
]

BENCHMARKS = [
    {"symbol": "^GSPC", "name": "S&P 500"},
    {"symbol": "^IXIC", "name": "NASDAQ"},
    {"symbol": "GC=F", "name": "Altın"},
    {"symbol": "^TNX", "name": "ABD 10Y"},
    {"symbol": "USDTRY=X", "name": "USD/TRY"},
]

SEC_HEADERS = {
    "User-Agent": "AtlasQuantTerminal/1.0 (atlasquant@example.com)",
    "Accept-Encoding": "identity",
}

def safe_float(v):
    try:
        if v is None:
            return None
        f = float(v)
        if f != f:  # NaN
            return None
        return f
    except Exception:
        return None

def http_get_json(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

# ==========================================
# 1. FRED CANLI MAKRO VERİLERİ (API Keysiz)
# ==========================================
def fetch_fred_csv(series_id):
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "AtlasQuantBot/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8")
    rows = []
    reader = csv.reader(io.StringIO(text))
    next(reader, None)
    for r in reader:
        if len(r) >= 2 and r[1] not in ("", "."):
            val = safe_float(r[1])
            if val is not None:
                rows.append((r[0], val))
    return rows

def fetch_macro():
    macro = {"source": "FRED", "updatedAt": datetime.now(timezone.utc).isoformat()}
    try:
        fed = fetch_fred_csv("FEDFUNDS")
        if fed:
            macro["fedDate"], macro["fedFundsRate"] = fed[-1][0], round(fed[-1][1], 2)
    except Exception as e:
        print(f"FRED FEDFUNDS hatası: {e}")

    try:
        cpi = fetch_fred_csv("CPIAUCSL")
        if len(cpi) >= 13:
            yoy = (cpi[-1][1] / cpi[-13][1] - 1) * 100
            macro["cpiDate"], macro["cpiYoY"] = cpi[-1][0], round(yoy, 2)
    except Exception as e:
        print(f"FRED CPIAUCSL hatası: {e}")

    try:
        core = fetch_fred_csv("CPILFESL")
        if len(core) >= 13:
            yoy = (core[-1][1] / core[-13][1] - 1) * 100
            macro["coreCpiYoY"] = round(yoy, 2)
    except Exception as e:
        print(f"FRED CPILFESL hatası: {e}")

    try:
        ppi = fetch_fred_csv("PPIACO")
        if len(ppi) >= 13:
            yoy = (ppi[-1][1] / ppi[-13][1] - 1) * 100
            macro["ppiDate"], macro["ppiYoY"] = ppi[-1][0], round(yoy, 2)
    except Exception as e:
        print(f"FRED PPIACO hatası: {e}")

    return macro

# ==========================================
# 2. BENCHMARK & USD/TRY VERİLERİ
# ==========================================
def fetch_benchmarks():
    out = []
    for b in BENCHMARKS:
        try:
            t = yf.Ticker(b["symbol"])
            hist = t.history(period="1y")
            if hist.empty:
                continue
            last_p = safe_float(hist["Close"].iloc[-1])
            first_p = safe_float(hist["Close"].iloc[0])
            ret_1y = None
            if last_p and first_p and first_p > 0:
                if b["symbol"] == "^TNX":
                    ret_1y = round(last_p, 2)
                else:
                    ret_1y = round(((last_p - first_p) / first_p) * 100, 2)
            out.append({
                "symbol": b["symbol"],
                "name": b["name"],
                "price": round(last_p, 2) if last_p else None,
                "return1YPct": ret_1y,
            })
        except Exception as e:
            print(f"Benchmark hatası ({b['symbol']}): {e}")
    return out

# ==========================================
# 3. SEC EDGAR API (ABD ŞİRKET TEMEL VERİLERİ)
# ==========================================
def load_sec_ticker_map():
    try:
        data = http_get_json("https://www.sec.gov/files/company_tickers.json", headers=SEC_HEADERS)
        mapping = {}
        for _, item in data.items():
            ticker = str(item.get("ticker", "")).upper().replace("-", ".")
            cik = str(item.get("cik_str", "")).zfill(10)
            if ticker and cik:
                mapping[ticker] = cik
        return mapping
    except Exception as e:
        print(f"SEC ticker map yüklenemedi: {e}")
        return {}

def sec_extract_series(facts, tags, unit="USD", mode="duration", period="annual", max_points=6):
    """
    SEC companyfacts JSON içinden en güncel yıllık (10-K) veya çeyreklik (10-Q/10-K)
    değerleri tarih -> değer sözlüğü olarak döndürür.
    """
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    by_end = {}

    for tag in tags:
        node = us_gaap.get(tag)
        if not node:
            continue
        units = node.get("units", {})
        items = units.get(unit)
        if not items:
            # Bazı hisse sayısı kalemleri 'shares' birimiyle gelir
            continue

        for it in items:
            form = it.get("form", "")
            end = it.get("end")
            val = safe_float(it.get("val"))
            if not end or val is None:
                continue

            if mode == "instant":
                # Bilanço kalemleri anlıktır
                if period == "annual" and form != "10-K":
                    continue
                if period == "quarterly" and form not in ("10-Q", "10-K"):
                    continue
                prev = by_end.get(end)
                # Daha yeni dosyalanmış (filed) değeri tercih et
                if not prev or it.get("filed", "") >= prev[1]:
                    by_end[end] = (val, it.get("filed", ""))
            else:
                start = it.get("start")
                if not start:
                    continue
                try:
                    d0 = datetime.strptime(start, "%Y-%m-%d")
                    d1 = datetime.strptime(end, "%Y-%m-%d")
                    days = (d1 - d0).days
                except Exception:
                    continue

                if period == "annual":
                    if form != "10-K" or not (340 <= days <= 380):
                        continue
                else:
                    # Çeyreklik akış verisi (yaklaşık 3 ay: 70-110 gün)
                    if form not in ("10-Q", "10-K") or not (70 <= days <= 115):
                        continue

                prev = by_end.get(end)
                if not prev or it.get("filed", "") >= prev[1]:
                    by_end[end] = (val, it.get("filed", ""))

        if len(by_end) >= 2:
            break

    return {k: v[0] for k, v in sorted(by_end.items())[-max_points:]}

def build_sec_statements(cik, period="annual"):
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    facts = http_get_json(url, headers=SEC_HEADERS)
    max_p = 5 if period == "annual" else 6

    rev_map = sec_extract_series(facts, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"], "USD", "duration", period, max_p)
    gp_map = sec_extract_series(facts, ["GrossProfit"], "USD", "duration", period, max_p)
    op_map = sec_extract_series(facts, ["OperatingIncomeLoss"], "USD", "duration", period, max_p)
    ni_map = sec_extract_series(facts, ["NetIncomeLoss", "ProfitLoss"], "USD", "duration", period, max_p)
    rd_map = sec_extract_series(facts, ["ResearchAndDevelopmentExpense"], "USD", "duration", period, max_p)
    da_map = sec_extract_series(facts, ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"], "USD", "duration", period, max_p)
    int_map = sec_extract_series(facts, ["InterestExpense", "InterestExpenseDebt"], "USD", "duration", period, max_p)
    eps_map = sec_extract_series(facts, ["EarningsPerShareDiluted", "EarningsPerShareBasic"], "USD/shares", "duration", period, max_p)

    inc_labels = sorted(set(rev_map.keys()) | set(ni_map.keys()))[-max_p:]
    income = {
        "labels": inc_labels,
        "revenue": [rev_map.get(d) for d in inc_labels],
        "grossProfit": [gp_map.get(d) for d in inc_labels],
        "operatingIncome": [op_map.get(d) for d in inc_labels],
        "ebitda": [
            (op_map.get(d) + da_map.get(d)) if (op_map.get(d) is not None and da_map.get(d) is not None) else None
            for d in inc_labels
        ],
        "netIncome": [ni_map.get(d) for d in inc_labels],
        "rd": [rd_map.get(d) for d in inc_labels],
        "da": [da_map.get(d) for d in inc_labels],
        "interestExpense": [int_map.get(d) for d in inc_labels],
        "eps": [round(eps_map[d], 2) if d in eps_map else None for d in inc_labels],
    }

    # Bilanço (instant)
    assets_map = sec_extract_series(facts, ["Assets"], "USD", "instant", period, max_p)
    ppe_map = sec_extract_series(facts, ["PropertyPlantAndEquipmentNet"], "USD", "instant", period, max_p)
    cash_map = sec_extract_series(facts, ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"], "USD", "instant", period, max_p)
    ltd_map = sec_extract_series(facts, ["LongTermDebtNoncurrent", "LongTermDebt"], "USD", "instant", period, max_p)
    std_map = sec_extract_series(facts, ["ShortTermBorrowings", "LongTermDebtCurrent", "DebtCurrent"], "USD", "instant", period, max_p)
    eq_map = sec_extract_series(facts, ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], "USD", "instant", period, max_p)
    ca_map = sec_extract_series(facts, ["AssetsCurrent"], "USD", "instant", period, max_p)
    cl_map = sec_extract_series(facts, ["LiabilitiesCurrent"], "USD", "instant", period, max_p)
    sh_map = sec_extract_series(facts, ["CommonStockSharesOutstanding"], "shares", "instant", period, max_p)

    bs_labels = sorted(set(assets_map.keys()) | set(eq_map.keys()))[-max_p:]
    total_debt = []
    net_debt = []
    for d in bs_labels:
        ltd = ltd_map.get(d) or 0.0
        std = std_map.get(d) or 0.0
        td = (ltd + std) if (d in ltd_map or d in std_map) else None
        total_debt.append(td)
        c = cash_map.get(d)
        net_debt.append((td - c) if (td is not None and c is not None) else None)

    balance = {
        "labels": bs_labels,
        "ppe": [ppe_map.get(d) for d in bs_labels],
        "totalAssets": [assets_map.get(d) for d in bs_labels],
        "cash": [cash_map.get(d) for d in bs_labels],
        "longTermDebt": [ltd_map.get(d) for d in bs_labels],
        "totalDebt": total_debt,
        "netDebt": net_debt,
        "equity": [eq_map.get(d) for d in bs_labels],
        "currentAssets": [ca_map.get(d) for d in bs_labels],
        "currentLiabilities": [cl_map.get(d) for d in bs_labels],
        "shares": [sh_map.get(d) for d in bs_labels],
    }

    # Nakit Akışı (duration)
    ocf_map = sec_extract_series(facts, ["NetCashProvidedByUsedInOperatingActivities"], "USD", "duration", period, max_p)
    capex_map = sec_extract_series(facts, ["PaymentsToAcquirePropertyPlantAndEquipment"], "USD", "duration", period, max_p)
    div_map = sec_extract_series(facts, ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"], "USD", "duration", period, max_p)
    buy_map = sec_extract_series(facts, ["PaymentsForRepurchaseOfCommonStock"], "USD", "duration", period, max_p)

    cf_labels = sorted(set(ocf_map.keys()) | set(capex_map.keys()))[-max_p:]
    fcf = []
    for d in cf_labels:
        o = ocf_map.get(d)
        cx = capex_map.get(d)
        if o is not None and cx is not None:
            fcf.append(o - abs(cx))
        else:
            fcf.append(None)

    cashflow = {
        "labels": cf_labels,
        "operatingCF": [ocf_map.get(d) for d in cf_labels],
        "capex": [capex_map.get(d) for d in cf_labels],
        "freeCF": fcf,
        "dividends": [div_map.get(d) for d in cf_labels],
        "buybacks": [buy_map.get(d) for d in cf_labels],
        "da": [da_map.get(d) for d in cf_labels],
    }

    return {"income": income, "balance": balance, "cashflow": cashflow, "source": "SEC_EDGAR"}

# ==========================================
# 4. YFINANCE TABLO ÇEKİCİ (Yedek & BIST)
# ==========================================
def df_row(df, names):
    if df is None or df.empty:
        return [None] * 0
    for n in names:
        if n in df.index:
            return [safe_float(v) for v in df.loc[n].values]
    return [None] * len(df.columns)

def extract_yf_statements(t, period="annual"):
    inc_df = t.financials if period == "annual" else t.quarterly_financials
    bs_df = t.balance_sheet if period == "annual" else t.quarterly_balance_sheet
    cf_df = t.cashflow if period == "annual" else t.quarterly_cashflow

    if inc_df is not None and not inc_df.empty:
        inc_df = inc_df.iloc[:, :6].iloc[:, ::-1]
        inc_labels = [str(c)[:10] for c in inc_df.columns]
    else:
        inc_labels = []

    if bs_df is not None and not bs_df.empty:
        bs_df = bs_df.iloc[:, :6].iloc[:, ::-1]
        bs_labels = [str(c)[:10] for c in bs_df.columns]
    else:
        bs_labels = []

    if cf_df is not None and not cf_df.empty:
        cf_df = cf_df.iloc[:, :6].iloc[:, ::-1]
        cf_labels = [str(c)[:10] for c in cf_df.columns]
    else:
        cf_labels = []

    income = {
        "labels": inc_labels,
        "revenue": df_row(inc_df, ["Total Revenue", "Operating Revenue"]),
        "grossProfit": df_row(inc_df, ["Gross Profit"]),
        "operatingIncome": df_row(inc_df, ["Operating Income", "EBIT"]),
        "ebitda": df_row(inc_df, ["EBITDA", "Normalized EBITDA"]),
        "netIncome": df_row(inc_df, ["Net Income", "Net Income Common Stockholders"]),
        "rd": df_row(inc_df, ["Research And Development"]),
        "da": df_row(inc_df, ["Reconciled Depreciation", "Depreciation And Amortization"]),
        "interestExpense": df_row(inc_df, ["Interest Expense"]),
        "eps": df_row(inc_df, ["Diluted EPS", "Basic EPS"]),
    }

    balance = {
        "labels": bs_labels,
        "ppe": df_row(bs_df, ["Net PPE", "Gross PPE"]),
        "totalAssets": df_row(bs_df, ["Total Assets"]),
        "cash": df_row(bs_df, ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"]),
        "longTermDebt": df_row(bs_df, ["Long Term Debt"]),
        "totalDebt": df_row(bs_df, ["Total Debt"]),
        "netDebt": df_row(bs_df, ["Net Debt"]),
        "equity": df_row(bs_df, ["Stockholders Equity", "Total Equity Gross Minority Interest"]),
        "currentAssets": df_row(bs_df, ["Current Assets"]),
        "currentLiabilities": df_row(bs_df, ["Current Liabilities"]),
        "shares": df_row(bs_df, ["Ordinary Shares Number", "Share Issued"]),
    }

    cashflow = {
        "labels": cf_labels,
        "operatingCF": df_row(cf_df, ["Operating Cash Flow", "Total Cash From Operating Activities"]),
        "capex": df_row(cf_df, ["Capital Expenditure"]),
        "freeCF": df_row(cf_df, ["Free Cash Flow"]),
        "dividends": df_row(cf_df, ["Cash Dividends Paid", "Common Stock Dividend Paid"]),
        "buybacks": df_row(cf_df, ["Repurchase Of Capital Stock"]),
        "da": df_row(cf_df, ["Depreciation And Amortization", "Depreciation"]),
    }

    return {"income": income, "balance": balance, "cashflow": cashflow, "source": "YFINANCE"}

# ==========================================
# 5. ANA ÇALIŞTIRMA
# ==========================================
def main():
    print("SEC ticker haritası yükleniyor...")
    sec_map = load_sec_ticker_map()
    print(f"SEC ticker sayısı: {len(sec_map)}")

    results = []
    for item in STOCKS:
        sym = item["symbol"]
        yf_sym = item["yfSymbol"]
        market = item["market"]
        print(f"Çekiliyor: {yf_sym} ({market})...")

        try:
            t = yf.Ticker(yf_sym)
            info = t.info or {}
            hist = t.history(period="1y")

            price = None
            change_pct = None
            price_history = []
            if hist is not None and not hist.empty:
                price = round(safe_float(hist["Close"].iloc[-1]), 2)
                if len(hist) >= 2:
                    prev_c = safe_float(hist["Close"].iloc[-2])
                    if prev_c and prev_c > 0:
                        change_pct = round(((price - prev_c) / prev_c) * 100, 2)
                for idx, row in hist.iterrows():
                    price_history.append({
                        "date": str(idx)[:10],
                        "open": round(safe_float(row["Open"]) or 0, 2),
                        "high": round(safe_float(row["High"]) or 0, 2),
                        "low": round(safe_float(row["Low"]) or 0, 2),
                        "close": round(safe_float(row["Close"]) or 0, 2),
                    })

            # Yedek olarak yfinance tablolarını hazırla
            yf_annual = extract_yf_statements(t, "annual")
            yf_quarterly = extract_yf_statements(t, "quarterly")

            annual_data = yf_annual
            quarterly_data = yf_quarterly

            # ABD hisselerinde SEC EDGAR verisini önceliklendir
            if market == "US":
                cik = sec_map.get(sym.upper().replace("-", "."))
                if cik:
                    try:
                        time.sleep(0.15)  # SEC rate limit dostu bekleme
                        sec_ann = build_sec_statements(cik, "annual")
                        if sec_ann["income"]["labels"] and sec_ann["balance"]["labels"]:
                            # Boş kalan dizileri yfinance ile tamamla
                            for k in ("income", "balance", "cashflow"):
                                if not sec_ann[k]["labels"]:
                                    sec_ann[k] = yf_annual[k]
                            annual_data = sec_ann

                        sec_q = build_sec_statements(cik, "quarterly")
                        if sec_q["income"]["labels"] and sec_q["balance"]["labels"]:
                            for k in ("income", "balance", "cashflow"):
                                if not sec_q[k]["labels"]:
                                    sec_q[k] = yf_quarterly[k]
                            quarterly_data = sec_q
                        print(f"  -> SEC EDGAR bağlandı ({sym} / CIK {cik})")
                    except Exception as se:
                        print(f"  -> SEC EDGAR hatası ({sym}), yfinance kullanılıyor: {se}")

            results.append({
                "symbol": sym,
                "yfSymbol": yf_sym,
                "market": market,
                "currency": info.get("currency") or ("TRY" if market == "BIST" else "USD"),
                "price": price if price is not None else safe_float(info.get("currentPrice")),
                "changePct": change_pct,
                "pe": round(safe_float(info.get("trailingPE")), 2) if safe_float(info.get("trailingPE")) else None,
                "forwardPe": round(safe_float(info.get("forwardPE")), 2) if safe_float(info.get("forwardPE")) else None,
                "pb": round(safe_float(info.get("priceToBook")), 2) if safe_float(info.get("priceToBook")) else None,
                "evEbitda": round(safe_float(info.get("enterpriseToEbitda")), 2) if safe_float(info.get("enterpriseToEbitda")) else None,
                "roePct": round(safe_float(info.get("returnOnEquity")) * 100, 2) if safe_float(info.get("returnOnEquity")) else None,
                "operatingMarginPct": round(safe_float(info.get("operatingMargins")) * 100, 2) if safe_float(info.get("operatingMargins")) else None,
                "debtToEquity": round(safe_float(info.get("debtToEquity")) / 100, 2) if safe_float(info.get("debtToEquity")) else None,
                "revenueGrowthPct": round(safe_float(info.get("revenueGrowth")) * 100, 2) if safe_float(info.get("revenueGrowth")) else None,
                "dividendYield": round(safe_float(info.get("dividendYield")) * 100, 2) if safe_float(info.get("dividendYield")) else None,
                "payoutRatio": round(safe_float(info.get("payoutRatio")) * 100, 2) if safe_float(info.get("payoutRatio")) else None,
                "annual": annual_data,
                "quarterly": quarterly_data,
                "priceHistory": price_history,
            })
        except Exception as e:
            print(f"Hata ({yf_sym}): {e}")

    payload = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "macro": fetch_macro(),
        "benchmarks": fetch_benchmarks(),
        "stocks": results,
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Tamamlandı! {len(results)} hisse data.json dosyasına yazıldı.")

if __name__ == "__main__":
    main()
