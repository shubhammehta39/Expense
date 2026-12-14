"""All calculations. Every function takes the transactions DataFrame from db.transactions()."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .categorizer import DISCRETIONARY, LEAKAGE, NEEDS, NEUTRAL


# ---------------------------------------------------------------- definitions
def is_neutral(df):
    return df["category"].isin(NEUTRAL)


def spend_rows(df):
    s = df[(df["amount"] < 0) & ~is_neutral(df)].copy()
    s["spend"] = -s["amount"]
    return s


def received_rows(df):
    return df[(df["amount"] > 0) & ~is_neutral(df)]


def months_span(df) -> float:
    if df.empty:
        return 1.0
    return max(((df["date"].max() - df["date"].min()).days + 1) / 30.44, 1.0)


def fy_of(d: pd.Timestamp) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"FY {y}-{str(y + 1)[-2:]}"


def _month(df):
    return df["date"].dt.to_period("M").dt.to_timestamp()


# ---------------------------------------------------------------- dashboard
def kpis(df: pd.DataFrame, full: pd.DataFrame | None = None) -> dict:
    full = df if full is None else full
    s, r = spend_rows(df), received_rows(df)
    received, spent = r["amount"].sum(), s["spend"].sum()
    days = max((df["date"].max() - df["date"].min()).days + 1, 1) if not df.empty else 1
    # latest known balance of every bank account (up to the end of the selected period)
    bal = full[(full["kind"] == "Bank account") & full["balance"].notna() & (full["date"] <= df["date"].max())]
    bank_balance = bal.sort_values(["date", "id"]).groupby("account")["balance"].last().sum() if not bal.empty else np.nan
    return {
        "received": received, "spent": spent, "net": received - spent,
        "rate": (received - spent) / received if received > 0 else np.nan,
        "avg_daily": spent / days, "avg_monthly": spent / months_span(df),
        "card_spend": s.loc[s["kind"] == "Credit card", "spend"].sum(),
        "invested": -df.loc[df["category"] == "Investments", "amount"].sum(),
        "salary": df.loc[(df["category"] == "Income") & (df["sub"] == "Salary"), "amount"].sum(),
        "bank_balance": bank_balance, "n": len(df), "avg_txn": s["spend"].mean() if len(s) else 0,
        "start": df["date"].min(), "end": df["date"].max(),
    }


def monthly(df) -> pd.DataFrame:
    d = df.assign(month=_month(df))
    rec = received_rows(d).groupby("month")["amount"].sum()
    sp = spend_rows(d).groupby("month")["spend"].sum()
    out = pd.DataFrame({"Received": rec, "Spent": sp}).fillna(0).sort_index()
    out["Saved"] = out["Received"] - out["Spent"]
    out["Savings rate"] = np.where(out["Received"] > 0, out["Saved"] / out["Received"], np.nan)
    out["Spend change"] = out["Spent"].pct_change()
    return out.reset_index()


def fy_summary(df) -> pd.DataFrame:
    d = df.assign(fy=df["date"].map(fy_of))
    rows = []
    for fy, g in d.groupby("fy"):
        k = kpis(g)
        cats = spend_rows(g).groupby("category")["spend"].sum()
        rows.append({"Financial year": fy, "Received": k["received"], "Spent": k["spent"], "Saved": k["net"],
                     "Savings rate": k["rate"], "Top category": cats.idxmax() if len(cats) else "-",
                     "Leakage (fees, tax, forex)": spend_rows(g).query("category in @LEAKAGE")["spend"].sum()})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- spending
def by_category(df) -> pd.DataFrame:
    s = spend_rows(df)
    if s.empty:
        return pd.DataFrame(columns=["category", "Spent", "Txns", "Share", "Per month"])
    out = s.groupby("category")["spend"].agg(["sum", "count"]).sort_values("sum", ascending=False)
    out.columns = ["Spent", "Txns"]
    out["Share"] = out["Spent"] / out["Spent"].sum()
    out["Per month"] = out["Spent"] / months_span(df)
    return out.reset_index()


def by_sub(df, category) -> pd.DataFrame:
    s = spend_rows(df)
    s = s[s["category"] == category]
    return s.assign(sub=s["sub"].replace("", "General")).groupby("sub")["spend"].sum() \
        .sort_values(ascending=False).reset_index()


def category_by_month(df, top=6) -> pd.DataFrame:
    s = spend_rows(df).assign(month=lambda x: _month(x))
    keep = s.groupby("category")["spend"].sum().nlargest(top).index
    s["category"] = np.where(s["category"].isin(keep), s["category"], "Everything else")
    return s.groupby(["month", "category"])["spend"].sum().reset_index()


def quarterly(df) -> pd.DataFrame:
    s = spend_rows(df).assign(q=lambda x: x["date"].dt.to_period("Q").astype(str))
    out = s.groupby("q")["spend"].sum().reset_index().rename(columns={"q": "Quarter", "spend": "Spent"})
    out["Change"] = out["Spent"].pct_change()
    return out


def daily(df) -> pd.DataFrame:
    s = spend_rows(df)
    if s.empty:
        return pd.DataFrame(columns=["date", "spend", "7-day avg"])
    d = s.groupby(s["date"].dt.normalize())["spend"].sum()
    d = d.reindex(pd.date_range(d.index.min(), d.index.max()), fill_value=0)
    return pd.DataFrame({"date": d.index, "spend": d.values, "7-day avg": d.rolling(7, min_periods=1).mean().values})


def weekday_weekend(df) -> tuple[pd.DataFrame, dict]:
    d = daily(df)
    if d.empty:
        return pd.DataFrame(), {}
    d["dow"] = d["date"].dt.day_name().str[:3]
    order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    by = d.groupby("dow")["spend"].mean().reindex(order).reset_index()
    we = d["date"].dt.dayofweek >= 5
    return by, {"weekday": d.loc[~we, "spend"].mean(), "weekend": d.loc[we, "spend"].mean()}


def top_merchants(df, n=10) -> pd.DataFrame:
    s = spend_rows(df)
    if s.empty:
        return pd.DataFrame()
    out = (s.groupby("merchant").agg(Spent=("spend", "sum"), Txns=("spend", "size"),
                                     Category=("category", lambda c: c.mode().iat[0]),
                                     Last=("date", "max"))
           .sort_values("Spent", ascending=False).head(n))
    out["Per year"] = out["Spent"] / months_span(df) * 12
    return out.reset_index()


def movers(df, period="M"):
    s = spend_rows(df).assign(p=lambda x: x["date"].dt.to_period(period))
    periods = sorted(s["p"].unique())
    if len(periods) >= 3 and df["date"].max() < periods[-1].end_time - pd.Timedelta(days=5):
        periods = periods[:-1]                    # skip a partial last period
    if len(periods) < 2:
        return pd.DataFrame(), None, None
    cur, prev = periods[-1], periods[-2]
    t = s[s["p"].isin([prev, cur])].pivot_table(index="category", columns="p", values="spend",
                                                aggfunc="sum", fill_value=0)
    t = t.reindex(columns=[prev, cur], fill_value=0)
    t.columns = ["Previous", "Latest"]
    t["Change"] = t["Latest"] - t["Previous"]
    t["Change %"] = np.where(t["Previous"] > 0, t["Change"] / t["Previous"], np.nan)
    return t.sort_values("Change", ascending=False).reset_index(), str(prev), str(cur)


def vs_average(df, full) -> pd.DataFrame:
    """Latest full month per category vs the average of the months before it."""
    s = spend_rows(full).assign(m=lambda x: x["date"].dt.to_period("M"))
    months = sorted(s["m"].unique())
    if len(months) >= 3 and full["date"].max() < months[-1].end_time - pd.Timedelta(days=5):
        months = months[:-1]
    if len(months) < 3:
        return pd.DataFrame()
    cur, hist = months[-1], months[:-1][-6:]
    p = s[s["m"].isin(hist + [cur])].pivot_table(index="category", columns="m", values="spend",
                                                 aggfunc="sum", fill_value=0)
    p = p.reindex(columns=hist + [cur], fill_value=0)
    out = pd.DataFrame({"Average": p[hist].mean(axis=1), "This month": p[cur]})
    out["Diff"] = out["This month"] - out["Average"]
    out["Diff %"] = np.where(out["Average"] > 0, out["Diff"] / out["Average"], np.nan)
    out.attrs["month"] = cur.strftime("%b %Y")
    return out.sort_values("Diff", ascending=False).reset_index()


# ---------------------------------------------------------------- recurring
def recurring(df) -> pd.DataFrame:
    s = df[df["amount"] < 0].copy()
    s["amt"] = -s["amount"]
    end = df["date"].max() if not df.empty else None
    rows = []
    for merch, g in s.groupby("merchant"):
        g = g.sort_values("date")
        if len(g) < 2:
            continue
        med = g["amt"].median()
        g = g[(g["amt"] - med).abs() <= max(0.25 * med, 1)]
        if len(g) < 2:
            continue
        if g["category"].iat[-1] in ("Food & Dining", "Groceries", "Transportation", "Shopping", "Cash", "Other") \
                and g["amt"].std() / g["amt"].mean() > 0.05:
            continue                                  # everyday spending at a regular shop isn't a "subscription"
        gaps = g["date"].diff().dt.days.dropna()
        mg = gaps.median()
        for label, lo, hi, per_year in (("Weekly", 6, 8, 52), ("Monthly", 26, 35, 12),
                                        ("Quarterly", 85, 95, 4), ("Yearly", 350, 380, 1)):
            if not (lo <= mg <= hi and gaps.between(lo - 4, hi + 4).mean() >= 0.6):
                continue
            if len(g) < 3 and label in ("Weekly", "Monthly"):
                cat0 = g["category"].iat[-1]
                if cat0 not in ("Entertainment", "Insurance", "EMI & Loans", "Investments", "Rent"):
                    continue
            cat = g["category"].mode().iat[0]
            kind = {"Entertainment": "Subscription", "EMI & Loans": "EMI", "Insurance": "Insurance",
                    "Investments": "SIP / investment", "Rent": "Rent", "Utilities": "Bill",
                    "Credit Card Payment": "Card bill"}.get(cat, "Other")
            amt = g["amt"].iloc[-3:].mean()
            active = (end - g["date"].max()).days <= mg * 1.6
            first, last = g["amt"].iloc[0], g["amt"].iloc[-1]
            others = (s["merchant"] == merch).sum() - len(g)
            rows.append({"Merchant": merch, "Type": kind, "Category": cat, "Every": label,
                         "Amount": round(amt, 2), "Per year": round(amt * per_year, 2), "Paid": len(g),
                         "Last paid": g["date"].max().date(),
                         "Next due": (g["date"].max() + pd.Timedelta(days=int(mg))).date() if active else None,
                         "Status": "Active" if active else "Stopped",
                         "Price up": bool(last > first * 1.03 and (g["amt"].round(0) == round(last)).sum() >= 2),
                         "Price change": last - first,
                         "Maybe forgotten": bool(active and kind == "Subscription" and others == 0 and len(g) >= 3)})
            break
    out = pd.DataFrame(rows)
    return out.sort_values(["Status", "Per year"], ascending=[True, False]).reset_index(drop=True) if len(out) else out


# ---------------------------------------------------------------- alerts
def duplicates(df, days=1) -> pd.DataFrame:
    # only merchant charges can be "charged twice"; transfers to people, investments and loan/rent payments are
    # often deliberately split into several equal payments (UPI limits, lump-sum investing)
    skip = LEAKAGE | {"Credit Card Payment", "Investments", "Transfers", "EMI & Loans", "Rent", "Cash"}
    s = df[(df["amount"] < 0) & ~df["category"].isin(skip)
           & ~df["description"].str.contains(r"(?i)\bp2a\b|imps|neft|rtgs", regex=True)].sort_values("date")
    ids = set()
    for _, g in s.groupby(["merchant", "amount"]):
        if len(g) < 2:
            continue
        dts, gid = g["date"].tolist(), g["id"].tolist()
        for i in range(1, len(g)):
            if (dts[i] - dts[i - 1]).days <= days:
                ids |= {gid[i - 1], gid[i]}
    return df[df["id"].isin(ids)].sort_values(["merchant", "date"])


def anomalies(df) -> pd.DataFrame:
    s = spend_rows(df)
    if len(s) < 10:
        return pd.DataFrame()
    why = {}
    for cat, g in s.groupby("category"):
        if cat in ("Transfers", "Investments", "EMI & Loans", "Rent"):
            continue                                   # these are lumpy by nature
        if len(g) >= 5:
            q1, q3 = g["spend"].quantile([.25, .75])
            lim = max(q3 + 3 * (q3 - q1), g["spend"].median() * 3)
            for i, r in g[g["spend"] > lim].iterrows():
                why.setdefault(i, []).append(f"{r['spend'] / g['spend'].median():.0f}× usual {cat}")
    p95 = s["spend"].quantile(.95)
    cnt = s.groupby("merchant")["id"].transform("size")
    big_new = s[(cnt == 1) & (s["spend"] >= max(p95, s["spend"].median() * 10))
                & (s["date"] > s["date"].min() + pd.Timedelta(days=7)) & (s["category"] != "Investments")]
    for i in big_new.nlargest(8, "spend").index:
        why.setdefault(i, []).append("big payment, new payee")
    if not why:
        return pd.DataFrame()
    out = df.loc[list(why)].copy()
    out["Why"] = ["; ".join(why[i]) for i in out.index]
    return out.sort_values("amount")


# ---------------------------------------------------------------- charges, cards, forex
def leakage(df) -> pd.DataFrame:
    s = spend_rows(df)
    s = s[s["category"].isin(LEAKAGE)]
    return s.assign(sub=s["sub"].replace("", "Other")).groupby(["category", "sub"])["spend"] \
        .agg(["sum", "count"]).reset_index().rename(columns={"sum": "Paid", "count": "Times", "sub": "Type"}) \
        .sort_values("Paid", ascending=False)


def leakage_by_account(df) -> pd.DataFrame:
    s = spend_rows(df)
    s = s[s["category"].isin(LEAKAGE)]
    return s.pivot_table(index="account", columns="category", values="spend", aggfunc="sum", fill_value=0) \
        .assign(Total=lambda x: x.sum(axis=1)).sort_values("Total", ascending=False).reset_index()


def cards(df) -> pd.DataFrame:
    c = df[df["kind"] == "Credit card"]
    rows = []
    for acc, g in c.groupby("account"):
        s = spend_rows(g)
        fees = lambda sub: s.loc[(s["category"] == "Bank Charges") & (s["sub"] == sub), "spend"].sum()
        gst = s.loc[(s["category"] == "Taxes") & (s["sub"] == "GST on bank fees"), "spend"].sum()
        forex = s.loc[s["category"] == "Forex", "spend"].sum()
        back = g.loc[(g["category"] == "Income") & (g["sub"] == "Cashback"), "amount"].sum()
        refunds = g.loc[(g["category"] == "Income") & (g["sub"] == "Refund"), "amount"].sum()
        other_fees = s.loc[(s["category"] == "Bank Charges") &
                           ~s["sub"].isin(["Annual fee", "Joining fee", "Interest charged", "Late fee"]), "spend"].sum()
        cost = fees("Annual fee") + fees("Joining fee") + fees("Interest charged") + fees("Late fee") + gst + forex \
            + other_fees - back
        purchases = s.loc[~s["category"].isin(LEAKAGE), "spend"].sum()
        rows.append({"Card": acc, "Spent": purchases, "Per month": purchases / months_span(g),
                     "Annual fee": fees("Annual fee"), "Joining fee": fees("Joining fee"),
                     "Interest": fees("Interest charged"), "Late fees": fees("Late fee"), "Other fees": other_fees,
                     "GST on fees": gst, "Forex": forex, "Cashback": back, "Refunds": refunds,
                     "Net cost of card": cost, "Cost % of spend": cost / purchases if purchases else np.nan})
    return pd.DataFrame(rows)


def international(df) -> pd.DataFrame:
    return df[(df["amount"] < 0) & ((df["currency"] != "") | (df["category"] == "Forex"))]


def by_currency(df) -> pd.DataFrame:
    i = international(df)
    i = i[i["category"] != "Forex"]
    if i.empty:
        return pd.DataFrame()
    return i.assign(cur=i["currency"].replace("FX", "Unknown"), spend=-i["amount"]) \
        .groupby("cur").agg(Spent=("spend", "sum"), Txns=("spend", "size"),
                            Foreign=("fx_amount", "sum")).reset_index().rename(columns={"cur": "Currency"}) \
        .sort_values("Spent", ascending=False)


# ---------------------------------------------------------------- income
def income(df) -> pd.DataFrame:
    r = received_rows(df)
    lab = np.where(r["category"] == "Income", r["sub"].replace("", "Other"),
                   np.where(r["category"] == "Transfers", "Transfers in", r["category"]))
    return r.assign(source=lab, month=_month(r)).groupby(["month", "source"])["amount"].sum().reset_index()


# ---------------------------------------------------------------- budget
def budget_status(df, budgets: dict, month: pd.Period) -> pd.DataFrame:
    s = spend_rows(df)
    cur = s[s["date"].dt.to_period("M") == month].groupby("category")["spend"].sum()
    avg = s.groupby("category")["spend"].sum() / months_span(df)
    days_in, today = month.days_in_month, min(df["date"].max(), month.end_time)
    elapsed = max((today - month.start_time).days + 1, 1) if today >= month.start_time else days_in
    cats = sorted(set(budgets) | set(cur.index), key=lambda c: -budgets.get(c, 0))
    rows = []
    for c in cats:
        b, a = budgets.get(c, 0), cur.get(c, 0)
        n_this = (s[(s["date"].dt.to_period("M") == month) & (s["category"] == c)]).shape[0]
        proj = a / elapsed * days_in if (elapsed < days_in and n_this >= 4) else a   # fixed bills don't extrapolate
        rows.append({"Category": c, "Budget": b, "Spent": a, "Left": b - a if b else np.nan,
                     "Used": a / b if b else np.nan, "Projected": proj, "Usual": avg.get(c, 0),
                     "Status": ("Over" if b and a > b else "On track to exceed" if b and proj > b * 1.05 else
                                "OK" if b else "No budget")})
    return pd.DataFrame(rows)


def suggested_budgets(df) -> dict:
    s = spend_rows(df)
    s = s[s["category"] != "Other"]
    m = s.assign(m=s["date"].dt.to_period("M")).groupby(["category", "m"])["spend"].sum().unstack(fill_value=0)
    out = {}
    for cat, row in m.iterrows():
        typical = row.median()
        target = typical if cat in NEEDS else typical * 0.9
        step = 10 if target < 500 else 100 if target < 5000 else 500 if target < 50000 else 1000
        out[cat] = float(np.ceil(target / step) * step) if target > 0 else 0
    return out


def needs_wants(df) -> dict:
    s = spend_rows(df)
    mo = months_span(df)
    inc = received_rows(df)["amount"].sum() / mo
    needs = s[s["category"].isin(NEEDS)]["spend"].sum() / mo
    wants = s[~s["category"].isin(NEEDS)]["spend"].sum() / mo
    return {"income": inc, "needs": needs, "wants": wants, "saved": inc - needs - wants}


def discretionary_monthly(df) -> pd.Series:
    s = spend_rows(df)
    return s[s["category"].isin(DISCRETIONARY)].groupby("category")["spend"].sum() / months_span(df)


# ---------------------------------------------------------------- cash flow (each month + total)
def _own_moves(df):
    """Money moving between your own accounts/cards — excluded from 'all money in/out' to avoid double counting."""
    return df["category"].isin(["Credit Card Payment", "Self Transfer"])


def cashflow(df) -> pd.DataFrame:
    """Everyday money in/out per month. Investments (Angel, SIPs…) are kept OUT — see invest_flow()."""
    d = df[~is_neutral(df)].assign(month=lambda x: _month(x))
    sal = (d["category"] == "Income") & (d["sub"] == "Salary")
    g = d.groupby("month")
    out = pd.DataFrame({
        "Money in": g["amount"].apply(lambda a: a[a > 0].sum()),
        "Money out": g["amount"].apply(lambda a: -a[a < 0].sum()),
    })
    out["Net"] = out["Money in"] - out["Money out"]
    out["Salary"] = d[sal].groupby("month")["amount"].sum()
    rec = received_rows(d)
    out["Other income"] = rec[~((rec["category"] == "Income") & (rec["sub"] == "Salary"))].groupby("month")["amount"].sum()
    out["Spent"] = spend_rows(d).groupby("month")["spend"].sum()
    out = out.fillna(0).sort_index()
    inc = out["Salary"] + out["Other income"]
    out["Savings rate"] = np.where(inc > 0, (inc - out["Spent"]) / inc, np.nan)
    out.index = out.index.strftime("%b %Y")
    tot = out.drop(columns="Savings rate").sum()
    ti = tot["Salary"] + tot["Other income"]
    tot["Savings rate"] = (ti - tot["Spent"]) / ti if ti > 0 else np.nan
    out.loc["Total"] = tot
    return out.reset_index(names="Month")


def invest_flow(df, platform: str | None = None) -> pd.DataFrame:
    """Money put into / taken out of investments per month (optionally one platform)."""
    d = df[df["category"] == "Investments"]
    if platform:
        d = d[d["merchant"] == platform]
    if d.empty:
        return pd.DataFrame()
    d = d.assign(month=_month(d))
    g = d.groupby("month")["amount"]
    out = pd.DataFrame({"Put in": g.apply(lambda a: -a[a < 0].sum()),
                        "Taken out": g.apply(lambda a: a[a > 0].sum()),
                        "Transactions": g.size()}).sort_index()
    out["Net invested"] = out["Put in"] - out["Taken out"]
    out.index = out.index.strftime("%b %Y")
    out.loc["Total"] = out.sum()
    return out.reset_index(names="Month")


def investments(df) -> pd.DataFrame:
    d = df[df["category"] == "Investments"]
    if d.empty:
        return pd.DataFrame()
    g = d.groupby("merchant")
    out = pd.DataFrame({"Put in": g["amount"].apply(lambda a: -a[a < 0].sum()),
                        "Taken out": g["amount"].apply(lambda a: a[a > 0].sum()),
                        "SIPs": g["sub"].apply(lambda x: (x == "SIP").sum()),
                        "Last": g["date"].max()})
    out["Net invested"] = out["Put in"] - out["Taken out"]
    return out.sort_values("Net invested", ascending=False).reset_index(names="Platform")


# ---------------------------------------------------------------- month explainers
def month_tops(df) -> pd.DataFrame:
    """Per month: biggest single money-in (and from whom) and biggest money-out (and to whom), counted rows only."""
    d = df[~is_neutral(df)].assign(month=lambda x: _month(x).dt.strftime("%b %Y"))
    rows = []
    for mth, g in d.groupby("month", sort=False):
        i, o = g[g["amount"] > 0], g[g["amount"] < 0]
        ri = i.loc[i["amount"].idxmax()] if len(i) else None
        ro = o.loc[o["amount"].idxmin()] if len(o) else None
        rows.append({"Month": mth,
                     "Top in": ri["amount"] if ri is not None else 0, "Top in from": ri["merchant"] if ri is not None else "",
                     "Top out": -ro["amount"] if ro is not None else 0, "Top out to": ro["merchant"] if ro is not None else ""})
    return pd.DataFrame(rows)


def label_money_in(r) -> str:
    if r["category"] == "Income":
        return {"Salary": "Salary", "Interest": "Interest", "Cashback": "Cashback", "Refund": "Refunds"}.get(r["sub"], "Other income")
    return {"Investments": "Investment withdrawals", "Self Transfer": "Own-account transfers",
            "Credit Card Payment": "Card payments received", "Transfers": "Money from people"}.get(r["category"], r["category"])


def month_detail(df, month: pd.Period, n=8) -> dict:
    m = df[df["date"].dt.to_period("M") == month]
    ins, outs = m[m["amount"] > 0].copy(), m[m["amount"] < 0].copy()
    ins["Source"] = ins.apply(label_money_in, axis=1) if len(ins) else []
    ins["Counted"] = ~is_neutral(ins) if len(ins) else []
    src = (ins.groupby(["Source", "Counted"])["amount"].agg(["sum", "count"]).reset_index()
           .rename(columns={"sum": "Amount", "count": "Txns"}).sort_values("Amount", ascending=False)) if len(ins) else pd.DataFrame()
    outs["spend"] = -outs["amount"]
    outs["Counted"] = ~is_neutral(outs) if len(outs) else []
    top_in = ins.nlargest(n, "amount")[["date", "merchant", "amount", "Source", "Counted", "description"]] if len(ins) else ins
    top_out = outs.nlargest(n, "spend")[["date", "merchant", "spend", "category", "Counted", "description"]] if len(outs) else outs
    prev = df[df["date"].dt.to_period("M") == month - 1]
    cat_now = _cat_spend(m)
    cat_prev = _cat_spend(prev)
    cmp = pd.DataFrame({"This month": cat_now, "Last month": cat_prev}).fillna(0)
    cmp["Change"] = cmp["This month"] - cmp["Last month"]
    return {"rows": m, "sources": src, "top_in": top_in, "top_out": top_out,
            "categories": cmp.sort_values("This month", ascending=False).reset_index(names="Category"),
            "prev": prev}


def _cat_spend(d) -> pd.Series:
    s = spend_rows(d)
    return s.groupby("category")["spend"].sum()
