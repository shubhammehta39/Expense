"""Answers questions about your money directly from the data (no AI needed).
Returns an answer + the transactions that support it. A local AI model, if enabled, only rephrases."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from . import analysis as A
from .categorizer import CATEGORIES, LEAKAGE

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

SYN = {"food": "Food & Dining", "dining": "Food & Dining", "eating out": "Food & Dining", "restaurant": "Food & Dining",
       "swiggy": "Food & Dining", "zomato": "Food & Dining", "grocer": "Groceries", "shopping": "Shopping",
       "travel": "Travel", "flight": "Travel", "hotel": "Travel", "transport": "Transportation",
       "cab": "Transportation", "uber": "Transportation", "fuel": "Transportation", "petrol": "Transportation",
       "utilit": "Utilities", "electricity": "Utilities", "internet": "Utilities", "mobile": "Utilities",
       "entertainment": "Entertainment", "netflix": "Entertainment", "subscription": "Entertainment",
       "health": "Healthcare", "medical": "Healthcare", "invest": "Investments", "sip": "Investments",
       "insurance": "Insurance", "rent": "Rent", "education": "Education", "course": "Education",
       "emi": "EMI & Loans", "loan": "EMI & Loans", "cash": "Cash", "atm": "Cash"}

EXAMPLES = ["How much did I spend last month?", "How much did I spend on food this year?",
            "Which category increased the most?", "How much did I pay in bank charges?",
            "How much did I spend on international transactions?", "Which credit card is costing me the most?",
            "How much did I save in the last six months?", "What are my top 10 merchants?",
            "Compare my last two months", "Where am I overspending?", "How much do I spend on average every month?"]

CUR_WORDS = {"thailand": "THB", "baht": "THB", "thb": "THB", "kenya": "KES", "kes": "KES", "tanzania": "TZS",
             "tzs": "TZS", "uganda": "UGX", "ugx": "UGX", "dollar": "USD", "usd": "USD", "america": "USD",
             "euro": "EUR", "eur": "EUR", "europe": "EUR", "pound": "GBP", "gbp": "GBP", "uk": "GBP",
             "dubai": "AED", "dirham": "AED", "aed": "AED", "singapore": "SGD", "sgd": "SGD", "japan": "JPY",
             "yen": "JPY", "malaysia": "MYR", "ringgit": "MYR"}

WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
           "ten": 10, "eleven": 11, "twelve": 12}


class Answer:
    def __init__(self, text, rows=None, table=None):
        self.text, self.rows, self.table = text, rows, table


# ---------------------------------------------------------------- parsing helpers
def _period(q: str, df: pd.DataFrame):
    end = df["date"].max().normalize()
    q2 = q
    for w, n in WORDNUM.items():
        q2 = re.sub(rf"\b{w}\b", str(n), q2)
    m = re.search(r"last (\d+) months?", q2)
    if m:
        n = int(m.group(1))
        start = (end.to_period("M") - (n - 1)).start_time
        return start, end, f"the last {n} months"
    if "last month" in q2 or "previous month" in q2:
        p = end.to_period("M") - 1
        return p.start_time, p.end_time, p.strftime("%B %Y")
    if "this month" in q2:
        p = end.to_period("M")
        return p.start_time, end, p.strftime("%B %Y")
    if "last quarter" in q2:
        p = end.to_period("Q") - 1
        return p.start_time, p.end_time, f"{p}"
    if "this quarter" in q2:
        p = end.to_period("Q")
        return p.start_time, end, f"{p}"
    if re.search(r"\b(financial year|fy|this fy)\b", q2):
        y = end.year if end.month >= 4 else end.year - 1
        return pd.Timestamp(y, 4, 1), end, f"FY {y}-{str(y + 1)[-2:]}"
    if "last year" in q2:
        return pd.Timestamp(end.year - 1, 1, 1), pd.Timestamp(end.year - 1, 12, 31), str(end.year - 1)
    if "this year" in q2:
        return pd.Timestamp(end.year, 1, 1), end, str(end.year)
    months = _months_in(q2, df)
    if len(months) == 1:
        p = months[0]
        return p.start_time, p.end_time, p.strftime("%B %Y")
    return df["date"].min(), end, "all your data"


def _months_in(q, df):
    found, end = [], df["date"].max()
    for w in re.findall(r"[a-z]+", q):
        if w in MONTHS:
            mnum = MONTHS[w]
            y = end.year if mnum <= end.month else end.year - 1
            yr = re.search(rf"{w}\w*\s+(20\d\d)", q)
            if yr:
                y = int(yr.group(1))
            p = pd.Period(year=y, month=mnum, freq="M")
            if p not in found:
                found.append(p)
    return found


def _category(q):
    for c in CATEGORIES:
        if c.lower() in q:
            return c
    for k, c in SYN.items():
        if re.search(rf"\b{k}", q):
            return c
    return None


def _merchant(q, df):
    for m in df["merchant"].dropna().unique():
        first = str(m).split()[0].lower()
        if len(first) >= 4 and re.search(rf"\b{re.escape(first)}\b", q):
            return m
    return None


def _rows(x):
    cols = ["date", "merchant", "amount", "category", "mode", "description"]
    return x.sort_values("date", ascending=False)[cols]


# ---------------------------------------------------------------- main
def answer(question: str, df: pd.DataFrame, money) -> Answer:
    q = question.lower().strip()
    if df.empty:
        return Answer("There's no data yet — import a statement first.")

    # compare two months
    months = _months_in(q, df)
    if "compare" in q or " vs " in q or "versus" in q:
        if len(months) < 2:
            mp = sorted(df["date"].dt.to_period("M").unique())
            months = mp[-3:-1] if len(mp) >= 3 and df["date"].max() < mp[-1].end_time - pd.Timedelta(days=5) else mp[-2:]
        a, b = sorted(months)[:2]
        s = A.spend_rows(df).assign(m=lambda x: x["date"].dt.to_period("M"))
        t = s[s["m"].isin([a, b])].pivot_table(index="category", columns="m", values="spend", aggfunc="sum",
                                               fill_value=0).reindex(columns=[a, b], fill_value=0)
        t.columns = [a.strftime("%b %Y"), b.strftime("%b %Y")]
        t["Change"] = t.iloc[:, 1] - t.iloc[:, 0]
        t = t.sort_values("Change", ascending=False)
        ta, tb = t.iloc[:, 0].sum(), t.iloc[:, 1].sum()
        up, dn = t.index[0], t.index[-1]
        txt = (f"You spent **{money(tb)}** in {b.strftime('%B')} vs **{money(ta)}** in {a.strftime('%B')} "
               f"({'+' if tb >= ta else ''}{money(tb - ta)}). Biggest rise: **{up}** (+{money(t.loc[up, 'Change'])}); "
               f"biggest drop: **{dn}** ({money(t.loc[dn, 'Change'])}).")
        return Answer(txt, table=t.reset_index())

    start, end, label = _period(q, df)
    d = df[(df["date"] >= start) & (df["date"] <= end)]
    if d.empty:
        return Answer(f"No transactions found for {label}.")

    if "top" in q and ("merchant" in q or "payee" in q or "shop" in q):
        n = int(re.search(r"top (\d+)", q).group(1)) if re.search(r"top (\d+)", q) else 10
        t = A.top_merchants(d, n)
        return Answer(f"Your top {len(t)} merchants for {label} add up to **{money(t['Spent'].sum())}**. "
                      f"#1 is **{t.iloc[0]['merchant']}** at {money(t.iloc[0]['Spent'])}.",
                      table=t[["merchant", "Spent", "Txns", "Category"]])

    if "increase" in q or "went up" in q or "grew" in q:
        per = "Q" if "quarter" in q else "M"
        mv, prev, cur = A.movers(df, per)
        if mv.empty:
            return Answer("I need at least two periods of data to compare.")
        r = mv.iloc[0]
        return Answer(f"**{r['category']}** increased the most: {money(r['Previous'])} in {prev} → "
                      f"{money(r['Latest'])} in {cur} (+{money(r['Change'])}).", table=mv.head(8))

    if "overspend" in q or "too much" in q or "cut" in q:
        va = A.vs_average(d, df)
        if va.empty:
            t = A.by_category(d).head(5)
            return Answer(f"Your biggest categories for {label}: " +
                          ", ".join(f"{r.category} ({money(r.Spent)})" for r in t.itertuples()) + ".", table=t)
        hot = va[va["Diff"] > 0].head(5)
        txt = f"Compared with your usual month, in **{va.attrs['month']}** you spent more on: " + \
              "; ".join(f"**{r.category}** +{money(r.Diff)}" for r in hot.itertuples()) + "."
        return Answer(txt, table=hot)

    if "credit card" in q or ("card" in q and ("cost" in q or "which" in q)):
        c = A.cards(d)
        if c.empty:
            return Answer("No credit-card statements imported yet.")
        c = c.sort_values("Net cost of card", ascending=False)
        r = c.iloc[0]
        return Answer(f"**{r['Card']}** costs you the most: {money(r['Net cost of card'])} in fees, interest, "
                      f"GST and forex (after cashback) on {money(r['Spent'])} of spending, {label}.",
                      table=c[["Card", "Spent", "Net cost of card", "Annual fee", "Interest", "Late fees", "Forex",
                               "Cashback"]])

    if any(w in q for w in ["charge", "fee", "bank charges", "penalt", "leak"]):
        lk = A.leakage(d)
        rows = A.spend_rows(d)
        rows = rows[rows["category"].isin(LEAKAGE)]
        if lk.empty:
            return Answer(f"No bank charges, taxes or forex fees found for {label}. 🎉")
        bc = lk.loc[lk["category"] == "Bank Charges", "Paid"].sum()
        return Answer(f"For {label} you paid **{money(lk['Paid'].sum())}** in total: bank charges {money(bc)}, "
                      f"taxes {money(lk.loc[lk['category'] == 'Taxes', 'Paid'].sum())}, forex "
                      f"{money(lk.loc[lk['category'] == 'Forex', 'Paid'].sum())}.", _rows(rows), lk)

    cur_hit = next((c for w, c in CUR_WORDS.items() if re.search(rf"\b{w}\b", q)), None)
    if cur_hit or "international" in q or "forex" in q or "foreign" in q or "abroad" in q:
        i = A.international(d)
        if cur_hit:
            i = i[i["currency"] == cur_hit]
            if i.empty:
                return Answer(f"No {cur_hit} transactions found for {label}.")
            fx_sum = i["fx_amount"].sum()
            return Answer(f"You spent **{money(-i['amount'].sum())}** in {cur_hit} transactions for {label}"
                          + (f" ({cur_hit} {fx_sum:,.2f} in local currency)." if fx_sum else "."), _rows(i))
        if i.empty:
            return Answer(f"No international transactions found for {label}.")
        fees = -i.loc[i["category"] == "Forex", "amount"].sum()
        return Answer(f"International spending for {label}: **{money(-i['amount'].sum() - fees)}** across "
                      f"{(i['category'] != 'Forex').sum()} transactions, plus **{money(fees)}** in forex fees.",
                      _rows(i), A.by_currency(d))

    if "save" in q or "saving" in q:
        mo = A.monthly(d)
        k = A.kpis(d, df)
        return Answer(f"For {label} you received {money(k['received'])}, spent {money(k['spent'])} and saved "
                      f"**{money(k['net'])}** ({k['rate']:.0%} savings rate)." if pd.notna(k["rate"]) else
                      f"You saved {money(k['net'])} for {label}.",
                      table=mo[["month", "Received", "Spent", "Saved"]])

    if "average" in q or "every month" in q or "per month" in q or "typical" in q:
        k = A.kpis(d, df)
        return Answer(f"On average you spend **{money(k['avg_monthly'])} a month** "
                      f"({money(k['avg_daily'])} a day), based on {label}.", table=A.by_category(d).head(8))

    if any(w in q for w in ["earn", "income", "salary", "received", "receive"]):
        r = A.received_rows(d)
        sal = r.loc[(r["category"] == "Income") & (r["sub"] == "Salary"), "amount"].sum()
        return Answer(f"You received **{money(r['amount'].sum())}** for {label}, of which salary was {money(sal)}.",
                      _rows(r), A.income(d).pivot_table(index="month", columns="source", values="amount",
                                                        aggfunc="sum", fill_value=0).reset_index())

    # default: spending, optionally filtered by category / merchant
    cat, mer = _category(q), _merchant(q, d)
    s = A.spend_rows(d)
    what = "in total"
    if mer:
        s, what = s[s["merchant"] == mer], f"at **{mer}**"
    elif cat:
        s, what = s[s["category"] == cat], f"on **{cat}**"
    if s.empty:
        return Answer(f"Nothing found {what.replace('**', '')} for {label}.")
    months_n = A.months_span(d)
    extra = f" — about {money(s['spend'].sum() / months_n)}/month" if months_n > 1.2 else ""
    return Answer(f"You spent **{money(s['spend'].sum())}** {what} for {label}, across {len(s)} transactions{extra}.",
                  _rows(s), A.by_category(s) if not (cat or mer) else None)
