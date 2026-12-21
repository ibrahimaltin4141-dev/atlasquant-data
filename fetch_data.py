import json
import csv
import io
import time
import urllib.request
from datetime import datetime, timezone
import yfinance as yf

# Takip edilen hisseler
STOCKS = [
    # ABD Hisseleri (Temel finansallar SEC EDGAR + Fiyatlar/Beklentiler/Haberler yfinance)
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

def period_key(date_str):
    if not date_str or len(date_str) < 7:
        return date_str
    return date_str[:7]  # YYYY-MM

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
# 3. SEC EDGAR API (TAM KAPSAMLI & NORMALİZE)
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

def _parse_days(start, end):
    try:
        d0 = datetime.strptime(start, "%Y-%m-%d")
        d1 = datetime.strptime(end, "%Y-%m-%d")
        return (d1 - d0).days
    except Exception:
        return None

def sec_extract_series(facts, tags, unit="USD", mode="duration", period="annual"):
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    merged = {}  # pk -> (val, filed, priority)

    for prio, tag in enumerate(tags):
        node = us_gaap.get(tag)
        if not node:
            continue
        items = node.get("units", {}).get(unit)
        if not items:
            continue

        direct = {}
        ytd_by_start = {}

        for it in items:
            form = it.get("form", "")
            end = it.get("end")
            val = safe_float(it.get("val"))
            filed = it.get("filed", "")
            if not end or val is None:
                continue

            if mode == "instant":
                if period == "annual" and form != "10-K":
                    continue
                if period == "quarterly" and form not in ("10-Q", "10-K"):
                    continue
                pk = period_key(end)
                prev = direct.get(pk)
                if not prev or filed >= prev[1]:
                    direct[pk] = (val, filed)
            else:
                start = it.get("start")
                days = _parse_days(start, end)
                if not start or days is None:
                    continue

                if period == "annual":
                    if form == "10-K" and 335 <= days <= 385:
                        pk = period_key(end)
                        prev = direct.get(pk)
                        if not prev or filed >= prev[1]:
                            direct[pk] = (val, filed)
                else:
                    if form not in ("10-Q", "10-K"):
                        continue
                    if 65 <= days <= 120:
                        pk = period_key(end)
                        prev = direct.get(pk)
                        if not prev or filed >= prev[1]:
                            direct[pk] = (val, filed)
                    elif 150 <= days <= 385:
                        ytd_by_start.setdefault(start, []).append((end, days, val, filed))

        if mode == "duration" and period == "quarterly":
            for start, rows in ytd_by_start.items():
                by_end = {}
                for end, days, val, filed in rows:
                    pk = period_key(end)
                    if pk not in by_end or filed >= by_end[pk][2]:
                        by_end[pk] = (days, val, filed)
                ordered = sorted(by_end.items(), key=lambda kv: kv[1][0])
                prev_val, prev_days = None, 0
                for pk, (days, val, filed) in ordered:
                    if pk not in direct and prev_val is not None:
                        diff_days = days - prev_days
                        if 65 <= diff_days <= 125:
                            direct[pk] = (val - prev_val, filed)
                    prev_val, prev_days = val, days

        for pk, (val, filed) in direct.items():
            if pk not in merged:
                merged[pk] = (val, filed, prio)
            else:
                _, old_filed, old_prio = merged[pk]
                if filed > old_filed or (filed == old_filed and prio < old_prio):
                    merged[pk] = (val, filed, prio)

    return {pk: v[0] for pk, v in merged.items()}

def build_sec_statements(cik, period="annual"):
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    facts = http_get_json(url, headers=SEC_HEADERS)
    max_p = 5 if period == "annual" else 6

    # --- GELİR TABLOSU ---
    rev = sec_extract_series(facts, ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet", "TotalRevenuesAndOtherIncome"], "USD", "duration", period)
    cor = sec_extract_series(facts, ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"], "USD", "duration", period)
    gp = sec_extract_series(facts, ["GrossProfit"], "USD", "duration", period)
    rd = sec_extract_series(facts, ["ResearchAndDevelopmentExpense"], "USD", "duration", period)
    sga_m = sec_extract_series(facts, ["SellingAndMarketingExpense", "SellingGeneralAndAdministrativeExpense"], "USD", "duration", period)
    ga = sec_extract_series(facts, ["GeneralAndAdministrativeExpense"], "USD", "duration", period)
    opex = sec_extract_series(facts, ["OperatingExpenses"], "USD", "duration", period)
    op = sec_extract_series(facts, ["OperatingIncomeLoss"], "USD", "duration", period)
    da_inc = sec_extract_series(facts, ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"], "USD", "duration", period)
    int_exp = sec_extract_series(facts, ["InterestExpense", "InterestExpenseDebt", "InterestExpenseNonoperating"], "USD", "duration", period)
    pretax = sec_extract_series(facts, ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"], "USD", "duration", period)
    tax = sec_extract_series(facts, ["IncomeTaxExpenseBenefit"], "USD", "duration", period)
    ni = sec_extract_series(facts, ["NetIncomeLoss", "ProfitLoss"], "USD", "duration", period)
    eps = sec_extract_series(facts, ["EarningsPerShareDiluted", "EarningsPerShareBasic"], "USD/shares", "duration", period)
    asset_sale = sec_extract_series(facts, ["GainLossOnSaleOfPropertyPlantEquipment", "GainLossOnDispositionOfAssets"], "USD", "duration", period)
    fx_gl = sec_extract_series(facts, ["ForeignCurrencyTransactionGainLossBeforeTax", "ForeignCurrencyTransactionGainLoss"], "USD", "duration", period)
    impairment = sec_extract_series(facts, ["AssetImpairmentCharges", "GoodwillImpairmentLoss", "ImpairmentOfLongLivedAssetsHeldForUse"], "USD", "duration", period)

    # --- BİLANÇO ---
    cash = sec_extract_series(facts, ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"], "USD", "instant", period)
    sti = sec_extract_series(facts, ["ShortTermInvestments", "MarketableSecuritiesCurrent"], "USD", "instant", period)
    ar = sec_extract_series(facts, ["AccountsReceivableNetCurrent", "AccountsReceivableNet"], "USD", "instant", period)
    inv = sec_extract_series(facts, ["InventoryNet"], "USD", "instant", period)
    ca = sec_extract_series(facts, ["AssetsCurrent"], "USD", "instant", period)
    ppe = sec_extract_series(facts, ["PropertyPlantAndEquipmentNet"], "USD", "instant", period)
    intang = sec_extract_series(facts, ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"], "USD", "instant", period)
    gw = sec_extract_series(facts, ["Goodwill"], "USD", "instant", period)
    assets = sec_extract_series(facts, ["Assets"], "USD", "instant", period)
    std = sec_extract_series(facts, ["ShortTermBorrowings", "LongTermDebtCurrent", "DebtCurrent"], "USD", "instant", period)
    ltd = sec_extract_series(facts, ["LongTermDebtNoncurrent", "LongTermDebt"], "USD", "instant", period)
    ap = sec_extract_series(facts, ["AccountsPayableCurrent", "AccountsPayable"], "USD", "instant", period)
    lease = sec_extract_series(facts, ["OperatingLeaseLiability", "OperatingLeaseLiabilityNoncurrent", "FinanceLeaseLiability"], "USD", "instant", period)
    cl = sec_extract_series(facts, ["LiabilitiesCurrent"], "USD", "instant", period)
    pic = sec_extract_series(facts, ["CommonStocksIncludingAdditionalPaidInCapital", "CommonStockValue", "AdditionalPaidInCapitalCommonStock"], "USD", "instant", period)
    re = sec_extract_series(facts, ["RetainedEarningsAccumulatedDeficit"], "USD", "instant", period)
    mi = sec_extract_series(facts, ["MinorityInterest", "RedeemableNoncontrollingInterestEquityCarryingAmount"], "USD", "instant", period)
    eq = sec_extract_series(facts, ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], "USD", "instant", period)
    sh = sec_extract_series(facts, ["CommonStockSharesOutstanding"], "shares", "instant", period)

    # --- NAKİT AKIŞI ---
    ocf = sec_extract_series(facts, ["NetCashProvidedByUsedInOperatingActivities"], "USD", "duration", period)
    capex = sec_extract_series(facts, ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets", "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets", "PaymentsForCapitalImprovements", "CapitalExpendituresIncurredButNotYetPaid"], "USD", "duration", period)
    da_cf = sec_extract_series(facts, ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "Depreciation"], "USD", "duration", period)
    debt_flow = sec_extract_series(facts, ["ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromDebtNetOfIssuanceCosts"], "USD", "duration", period)
    divs = sec_extract_series(facts, ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"], "USD", "duration", period)
    buys = sec_extract_series(facts, ["PaymentsForRepurchaseOfCommonStock"], "USD", "duration", period)
    eq_iss = sec_extract_series(facts, ["ProceedsFromIssuanceOfCommonStock"], "USD", "duration", period)

    common_keys = sorted(set(rev.keys()) | set(ni.keys()) | set(assets.keys()))
    labels = common_keys[-max_p:]

    gp_out, cor_out, op_out, da_out, ebitda_out, fcf_out = [], [], [], [], [], []
    total_debt_out, net_debt_out, cash_total_out = [], [], []
    capex_out, div_out, buy_out, int_out, rd_out = [], [], [], [], []

    for k in labels:
        r_v = rev.get(k)
        c_v = abs(cor[k]) if k in cor and cor[k] is not None else None
        g_v = gp.get(k)
        if g_v is None and r_v is not None and c_v is not None:
            g_v = r_v - c_v
        if c_v is None and r_v is not None and g_v is not None:
            c_v = r_v - g_v
        gp_out.append(g_v)
        cor_out.append(c_v)

        o_v = op.get(k)
        oe_v = opex.get(k)
        if o_v is None and g_v is not None and oe_v is not None:
            o_v = g_v - abs(oe_v)
        op_out.append(o_v)

        d_v = da_inc.get(k) if k in da_inc else da_cf.get(k)
        d_v = abs(d_v) if d_v is not None else None
        da_out.append(d_v)

        ebitda_out.append((o_v + d_v) if (o_v is not None and d_v is not None) else None)

        o_cf = ocf.get(k)
        cx_v = abs(capex[k]) if k in capex and capex[k] is not None else None
        capex_out.append(cx_v)
        fcf_out.append((o_cf - cx_v) if (o_cf is not None and cx_v is not None) else None)

        div_out.append(abs(divs[k]) if k in divs and divs[k] is not None else None)
        buy_out.append(abs(buys[k]) if k in buys and buys[k] is not None else None)
        int_out.append(abs(int_exp[k]) if k in int_exp and int_exp[k] is not None else None)
        rd_out.append(abs(rd[k]) if k in rd and rd[k] is not None else None)

        c_main = cash.get(k)
        c_sti = sti.get(k) or 0.0
        c_tot = (c_main + c_sti) if c_main is not None else None
        cash_total_out.append(c_tot)

        has_debt = (k in ltd) or (k in std)
        td = ((ltd.get(k) or 0.0) + (std.get(k) or 0.0)) if has_debt else None
        total_debt_out.append(td)
        net_debt_out.append((td - c_tot) if (td is not None and c_tot is not None) else None)

    income = {
        "labels": labels,
        "revenue": [rev.get(k) for k in labels],
        "costOfRevenue": cor_out,
        "grossProfit": gp_out,
        "rd": rd_out,
        "sgaMarketing": [abs(sga_m[k]) if k in sga_m and sga_m[k] is not None else None for k in labels],
        "ga": [abs(ga[k]) if k in ga and ga[k] is not None else None for k in labels],
        "da": da_out,
        "operatingIncome": op_out,
        "ebitda": ebitda_out,
        "interestExpense": int_out,
        "pretaxIncome": [pretax.get(k) for k in labels],
        "taxExpense": [tax.get(k) for k in labels],
        "assetSale": [asset_sale.get(k) for k in labels],
        "fxGainLoss": [fx_gl.get(k) for k in labels],
        "impairment": [abs(impairment[k]) if k in impairment and impairment[k] is not None else None for k in labels],
        "monetaryGainLoss": [None for _ in labels],
        "netIncome": [ni.get(k) for k in labels],
        "eps": [round(eps[k], 2) if k in eps else None for k in labels],
    }

    balance = {
        "labels": labels,
        "cash": cash_total_out,
        "receivables": [ar.get(k) for k in labels],
        "inventory": [inv.get(k) for k in labels],
        "currentAssets": [ca.get(k) for k in labels],
        "ppe": [ppe.get(k) for k in labels],
        "intangibles": [intang.get(k) for k in labels],
        "goodwill": [gw.get(k) for k in labels],
        "totalAssets": [assets.get(k) for k in labels],
        "shortTermDebt": [std.get(k) for k in labels],
        "longTermDebt": [ltd.get(k) for k in labels],
        "totalDebt": total_debt_out,
        "payables": [ap.get(k) for k in labels],
        "leaseLiability": [lease.get(k) for k in labels],
        "currentLiabilities": [cl.get(k) for k in labels],
        "paidInCapital": [pic.get(k) for k in labels],
        "retainedEarnings": [re.get(k) for k in labels],
        "minorityInterest": [mi.get(k) for k in labels],
        "equity": [eq.get(k) for k in labels],
        "netDebt": net_debt_out,
        "shares": [sh.get(k) for k in labels],
    }

    cashflow = {
        "labels": labels,
        "operatingCF": [ocf.get(k) for k in labels],
        "capex": capex_out,
        "freeCF": fcf_out,
        "da": da_out,
        "debtFlow": [debt_flow.get(k) for k in labels],
        "dividends": div_out,
        "buybacks": buy_out,
        "equityIssuance": [eq_iss.get(k) for k in labels],
    }

    return {"income": income, "balance": balance, "cashflow": cashflow, "source": "SEC_EDGAR_FULL"}

# ==========================================
# 4. YFINANCE TABLO ÇEKİCİ (BIST & Yedek)
# ==========================================
def df_row(df, names):
    if df is None or df.empty:
        return []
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
        inc_labels = [period_key(str(c)[:10]) for c in inc_df.columns]
    else:
        inc_labels = []

    if bs_df is not None and not bs_df.empty:
        bs_df = bs_df.iloc[:, :6].iloc[:, ::-1]
        bs_labels = [period_key(str(c)[:10]) for c in bs_df.columns]
    else:
        bs_labels = []

    if cf_df is not None and not cf_df.empty:
        cf_df = cf_df.iloc[:, :6].iloc[:, ::-1]
        cf_labels = [period_key(str(c)[:10]) for c in cf_df.columns]
    else:
        cf_labels = []

    income = {
        "labels": inc_labels,
        "revenue": df_row(inc_df, ["Total Revenue", "Operating Revenue"]),
        "costOfRevenue": df_row(inc_df, ["Cost Of Revenue", "Reconciled Cost Of Revenue"]),
        "grossProfit": df_row(inc_df, ["Gross Profit"]),
        "rd": df_row(inc_df, ["Research And Development"]),
        "sgaMarketing": df_row(inc_df, ["Selling General And Administration"]),
        "ga": df_row(inc_df, ["General And Administrative Expense"]),
        "da": df_row(inc_df, ["Reconciled Depreciation", "Depreciation And Amortization"]),
        "operatingIncome": df_row(inc_df, ["Operating Income", "EBIT"]),
        "ebitda": df_row(inc_df, ["EBITDA", "Normalized EBITDA"]),
        "interestExpense": df_row(inc_df, ["Interest Expense"]),
        "pretaxIncome": df_row(inc_df, ["Pretax Income"]),
        "taxExpense": df_row(inc_df, ["Tax Provision"]),
        "assetSale": df_row(inc_df, ["Gain On Sale Of Ppe"]),
        "fxGainLoss": df_row(inc_df, ["Foreign Exchange Gains Losses"]),
        "impairment": df_row(inc_df, ["Impairment Of Capital Assets"]),
        "monetaryGainLoss": [None] * len(inc_labels),
        "netIncome": df_row(inc_df, ["Net Income", "Net Income Common Stockholders"]),
        "eps": df_row(inc_df, ["Diluted EPS", "Basic EPS"]),
    }

    balance = {
        "labels": bs_labels,
        "cash": df_row(bs_df, ["Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments"]),
        "receivables": df_row(bs_df, ["Accounts Receivable", "Receivables"]),
        "inventory": df_row(bs_df, ["Inventory"]),
        "currentAssets": df_row(bs_df, ["Current Assets"]),
        "ppe": df_row(bs_df, ["Net PPE", "Gross PPE"]),
        "intangibles": df_row(bs_df, ["Other Intangible Assets", "Goodwill And Other Intangible Assets"]),
        "goodwill": df_row(bs_df, ["Goodwill"]),
        "totalAssets": df_row(bs_df, ["Total Assets"]),
        "shortTermDebt": df_row(bs_df, ["Current Debt", "Current Debt And Capital Lease Obligation"]),
        "longTermDebt": df_row(bs_df, ["Long Term Debt"]),
        "totalDebt": df_row(bs_df, ["Total Debt"]),
        "payables": df_row(bs_df, ["Accounts Payable", "Payables"]),
        "leaseLiability": df_row(bs_df, ["Long Term Capital Lease Obligation", "Capital Lease Obligations"]),
        "currentLiabilities": df_row(bs_df, ["Current Liabilities"]),
        "paidInCapital": df_row(bs_df, ["Common Stock", "Additional Paid In Capital"]),
        "retainedEarnings": df_row(bs_df, ["Retained Earnings"]),
        "minorityInterest": df_row(bs_df, ["Minority Interest"]),
        "equity": df_row(bs_df, ["Stockholders Equity", "Total Equity Gross Minority Interest"]),
        "netDebt": df_row(bs_df, ["Net Debt"]),
        "shares": df_row(bs_df, ["Ordinary Shares Number", "Share Issued"]),
    }

    cashflow = {
        "labels": cf_labels,
        "operatingCF": df_row(cf_df, ["Operating Cash Flow", "Total Cash From Operating Activities"]),
        "capex": df_row(cf_df, ["Capital Expenditure"]),
        "freeCF": df_row(cf_df, ["Free Cash Flow"]),
        "da": df_row(cf_df, ["Depreciation And Amortization", "Depreciation"]),
        "debtFlow": df_row(cf_df, ["Issuance Of Debt", "Long Term Debt Issuance"]),
        "dividends": df_row(cf_df, ["Cash Dividends Paid", "Common Stock Dividend Paid"]),
        "buybacks": df_row(cf_df, ["Repurchase Of Capital Stock"]),
        "equityIssuance": df_row(cf_df, ["Issuance Of Capital Stock"]),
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

            # --- BEKLENTİLER: TAHMİNLER, REVİZYON & SÜRPRİZLER ---
            expectations = {
                "targetLow": safe_float(info.get("targetLowPrice")),
                "targetMean": safe_float(info.get("targetMeanPrice")),
                "targetHigh": safe_float(info.get("targetHighPrice")),
                "targetMedian": safe_float(info.get("targetMedianPrice")),
                "analystCount": info.get("numberOfAnalystOpinions"),
                "recommendation": info.get("recommendationKey"),
                "surprises": [],
                "epsTrend": [],
                "guidance": []
            }
            try:
                eh = t.earnings_history
                if eh is not None and not eh.empty:
                    for idx, row in eh.tail(6).iterrows():
                        est = safe_float(row.get("epsEstimate"))
                        act = safe_float(row.get("epsActual"))
                        surp_pct = safe_float(row.get("surprisePercent"))
                        expectations["surprises"].append({
                            "date": str(idx)[:10],
                            "estimate": round(est, 2) if est is not None else None,
                            "actual": round(act, 2) if act is not None else None,
                            "surprisePct": round(surp_pct * 100, 1) if surp_pct is not None else None
                        })
            except Exception as ee:
                print(f"  -> earnings_history hatası ({sym}): {ee}")

            try:
                et = t.eps_trend
                if et is not None and not et.empty:
                    for per in et.index:
                        r = et.loc[per]
                        expectations["epsTrend"].append({
                            "period": str(per),
                            "current": safe_float(r.get("current")),
                            "d7": safe_float(r.get("7daysAgo")),
                            "d30": safe_float(r.get("30daysAgo")),
                            "d60": safe_float(r.get("60daysAgo")),
                            "d90": safe_float(r.get("90daysAgo")),
                        })
            except Exception as te:
                print(f"  -> eps_trend hatası ({sym}): {te}")

            # --- NİTELİKSEL & OLAY VERİSİ ---
            events = {
                "nextEarnings": None,
                "news": [],
                "filingsUrl": (
                    f"https://www.kap.org.tr/tr/bist-sirketler"
                    if market == "BIST"
                    else f"https://www.sec.gov/edgar/search/#/entityName={sym}"
                ),
            }
            try:
                cal = t.calendar
                if isinstance(cal, dict) and cal.get("Earnings Date"):
                    ed = cal["Earnings Date"]
                    events["nextEarnings"] = str(ed[0])[:10] if isinstance(ed, list) and ed else str(ed)[:10]
            except Exception as ce:
                print(f"  -> calendar hatası ({sym}): {ce}")

            try:
                raw_news = t.news or []
                for n in raw_news[:6]:
                    content = n.get("content", {}) if isinstance(n.get("content"), dict) else {}
                    title = n.get("title") or content.get("title")
                    link = n.get("link") or (content.get("canonicalUrl", {}) or {}).get("url")
                    pub = n.get("publisher") or (content.get("provider", {}) or {}).get("displayName")
                    if title:
                        events["news"].append({
                            "title": title,
                            "publisher": pub or "Haber",
                            "url": link or events["filingsUrl"],
                        })
            except Exception as ne:
                print(f"  -> news hatası ({sym}): {ne}")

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

            yf_annual = extract_yf_statements(t, "annual")
            yf_quarterly = extract_yf_statements(t, "quarterly")

            annual_data = yf_annual
            quarterly_data = yf_quarterly

            if market == "US":
                cik = sec_map.get(sym.upper().replace("-", "."))
                if cik:
                    try:
                        time.sleep(0.15)
                        sec_ann = build_sec_statements(cik, "annual")
                        if sec_ann["income"]["labels"] and sec_ann["balance"]["labels"]:
                            annual_data = sec_ann
                        sec_q = build_sec_statements(cik, "quarterly")
                        if sec_q["income"]["labels"] and sec_q["balance"]["labels"]:
                            quarterly_data = sec_q
                        print(f"  -> SEC EDGAR FULL bağlandı ({sym} / CIK {cik})")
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
                "expectations": expectations,
                "events": events,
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
