"""Flags (things to check) and suggestions (things to do), ranked by money involved."""
from __future__ import annotations

import pandas as pd

from . import analysis as A


def _f(level, title, detail="", value=0.0, page=None):
    return {"level": level, "title": title, "detail": detail, "value": float(value or 0), "page": page}


def build(df: pd.DataFrame, full: pd.DataFrame, budgets: dict, money) -> list[dict]:
    out = []
    if df.empty:
        return out
    k = A.kpis(df, full)

    # ---- alerts: possible money lost
    d = A.duplicates(df)
    if len(d):
        out.append(_f("alert", f"{len(d)} possible duplicate charges",
                      f"{money(-d['amount'].sum() / 2)} may have been charged twice", -d["amount"].sum() / 2, "alerts"))
    lk = A.leakage(df)
    late = lk.loc[lk["Type"].isin(["Late fee", "Interest charged"]), "Paid"].sum()
    if late > 0:
        out.append(_f("alert", f"{money(late)} in late fees / card interest",
                      "Set card autopay to the full amount due — this is 100% avoidable", late, "cards"))
    an = A.anomalies(df)
    if len(an):
        out.append(_f("watch", f"{len(an)} unusual transactions",
                      f"Largest: {money(-an['amount'].min())} — {an.sort_values('amount').iloc[0]['merchant']}",
                      -an["amount"].sum(), "alerts"))

    # ---- big transfers counted as income (often your own other account)
    sal = df.loc[(df["category"] == "Income") & (df["sub"] == "Salary"), "amount"]
    ref = sal.median() if len(sal) else A.received_rows(df)["amount"].median()
    big = df[(df["category"] == "Transfers") & (df["amount"] > 0) & (df["amount"] >= max(ref * 0.5, 20000))]
    for _, r in big.nlargest(3, "amount").iterrows():
        out.append(_f("watch", f"{money(r['amount'])} from {r['merchant']} counted as income",
                      f"{r['date']:%d %b %Y}. If this is your own account, mark it Self Transfer "
                      "(Customise → My own accounts)", r["amount"], "customise"))

    # ---- leakage
    fx = lk.loc[lk["category"] == "Forex", "Paid"].sum()
    if fx > 0:
        out.append(_f("watch", f"{money(fx)} paid in forex markup & fees",
                      "A zero-forex card or a forex/travel card avoids the ~3.5% markup + GST", fx, "charges"))
    bank = lk.loc[(lk["category"] == "Bank Charges") & ~lk["Type"].isin(["Late fee", "Interest charged"]), "Paid"].sum()
    gst = lk.loc[lk["Type"] == "GST on bank fees", "Paid"].sum()
    if bank + gst > 0:
        out.append(_f("watch", f"{money(bank + gst)} in bank charges (incl. {money(gst)} GST)",
                      "Ask for annual-fee waivers and check minimum-balance rules", bank + gst, "charges"))

    # ---- subscriptions
    rec = A.recurring(full)
    if len(rec):
        act = rec[rec["Status"] == "Active"]
        up = act[act["Price up"]]
        for _, r in up.head(3).iterrows():
            out.append(_f("watch", f"{r['Merchant']} price went up",
                          f"Now {money(r['Amount'])}/{r['Every'].lower().rstrip('ly') or 'cycle'} "
                          f"(+{money(r['Price change'])})", r["Price change"] * 12, "recurring"))
        subs = act[act["Type"] == "Subscription"]
        if len(subs):
            out.append(_f("tip", f"{len(subs)} auto-renewing subscription(s) — {money(subs['Per year'].sum())}/year",
                          ", ".join(subs["Merchant"].head(4)) + ". Still using all of them?",
                          subs["Per year"].sum() * 0.3, "recurring"))

    # ---- overspending vs your own average
    va = A.vs_average(df, full)
    if len(va):
        hot = va[(va["Diff %"] > 0.3) & (va["Diff"] > max(500, k["avg_monthly"] * 0.03))]
        for _, r in hot.head(3).iterrows():
            out.append(_f("watch", f"{r['category']} is up {r['Diff %']:.0%} in {va.attrs['month']}",
                          f"{money(r['This month'])} vs your usual {money(r['Average'])}", r["Diff"], "spending"))

    # ---- budgets
    if budgets:
        cur = full["date"].max().to_period("M")
        bs = A.budget_status(full, budgets, cur)
        over = bs[bs["Status"].isin(["Over", "On track to exceed"])]
        for _, r in over.head(3).iterrows():
            msg = f"Over by {money(r['Spent'] - r['Budget'])}" if r["Status"] == "Over" else \
                f"Heading for {money(r['Projected'])} vs {money(r['Budget'])}"
            out.append(_f("alert" if r["Status"] == "Over" else "watch", f"{r['Category']} budget",
                          msg, r["Projected"] - r["Budget"], "budget"))

    # ---- savings
    if pd.notna(k["rate"]):
        if k["rate"] < 0:
            out.append(_f("alert", "You spent more than you received",
                          f"Net {money(k['net'])} over this period", -k["net"], "income"))
        elif k["rate"] < 0.2:
            out.append(_f("watch", f"Savings rate is {k['rate']:.0%}",
                          "A common target is 20%+. See the Calculator → What-if", 0, "calculator"))
        else:
            out.append(_f("good", f"Savings rate {k['rate']:.0%}", f"You kept {money(k['net'])} — nice", 0, None))

    # ---- discretionary tip
    disc = A.discretionary_monthly(df)
    if len(disc) and disc.max() > 0:
        cat, m = disc.idxmax(), disc.max()
        cut = m * 0.25 * 12
        fv = sum((m * 0.25) * (1 + 0.12 / 12) ** i for i in range(120))
        out.append(_f("tip", f"Trim {cat} by 25% → save {money(cut)}/year",
                      f"Invested at 12% for 10 years that's ≈ {money(fv)}", cut, "calculator"))

    # ---- cash
    s = A.spend_rows(df)
    cash = s.loc[s["category"] == "Cash", "spend"].sum()
    if s["spend"].sum() and cash / s["spend"].sum() > 0.15:
        out.append(_f("tip", f"{cash / s['spend'].sum():.0%} of spending is cash",
                      "Cash can't be categorised — pay digitally to see where it goes", 0, "spending"))

    from . import db
    off = set((db.get_setting("flags_off", "") or "").split(",")) - {""}
    group = lambda f: ("dup" if "duplicate" in f["title"] else
                       "fees" if any(w in f["title"] for w in ("fee", "forex", "charges", "interest")) else
                       "subs" if "subscription" in f["title"] or "price went up" in f["title"] else
                       "budget" if "budget" in f["title"] else
                       "over" if " is up " in f["title"] else
                       "tips" if f["level"] == "tip" else "other")
    out = [f for f in out if group(f) not in off]
    order = {"alert": 0, "watch": 1, "tip": 2, "good": 3}
    return sorted(out, key=lambda x: (order[x["level"]], -x["value"]))
