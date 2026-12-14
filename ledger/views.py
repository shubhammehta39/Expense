"""Every page of the app. Each function reads the shared context from st.session_state.ctx."""
from __future__ import annotations

import io

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from . import analysis as A
from . import assistant as Q
from . import calc as K
from . import categorizer as C
from . import db, insights
from . import local_ai as AI
from . import parser as P
from . import ui
from .sample_data import sample_statement_csv, sample_card_csv


def ctx():
    return st.session_state.ctx


def _need_data():
    c = ctx()
    if c["full"].empty:
        ui.empty("No statements yet. Go to Import & data to add one (or load the sample).")
        if st.button("Go to Import & data", type="primary"):
            st.switch_page(st.session_state.pages["data"])
        st.stop()
    if c["df"].empty:
        ui.empty("No transactions in the selected period / accounts.")
        st.stop()
    return c


# =============================================================== OVERVIEW
def overview():
    c = _need_data()
    df, full, m, sym = c["df"], c["full"], c["money"], c["sym"]
    k = A.kpis(df, full)
    ui.header("Overview", f"{c['label']} · {k['start']:%d %b %Y} – {k['end']:%d %b %Y} · {k['n']:,} transactions")
    cf = A.cashflow(df)
    tot = cf.iloc[-1]
    inv = A.invest_flow(df)
    itot = inv.iloc[-1] if len(inv) else pd.Series({"Put in": 0, "Taken out": 0, "Net invested": 0})
    ui.kpis([("Money in", m(tot["Money in"], True), "excl. investments"),
             ("Money out", m(tot["Money out"], True), "excl. investments"),
             ("Salary", m(tot["Salary"], True), f"{m(tot['Other income'], True)} other income"),
             ("Spent", m(tot["Spent"], True), f"{m(k['avg_monthly'])} / month"),
             ("Saved", m(tot["Net"], True), f"{ui.pct(tot['Savings rate'])} of income"),
             ("Net invested", m(itot["Net invested"], True),
              f"in {m(itot['Put in'], True)} · out {m(itot['Taken out'], True)}")])
    st.caption("Investments (Angel One, SIPs…) are kept out of Money in / out — see the Investments section below. "
               "Card-bill payments and transfers between your own accounts are also excluded.")

    left, right = st.columns([1.75, 1], gap="large")
    with left:
        st.markdown("### Money in vs money out")
        mo = cf.iloc[:-1]
        fig = go.Figure()
        fig.add_bar(x=mo["Month"], y=mo["Money in"], name="Money in", marker=dict(color=ui.RECEIVED, cornerradius=4),
                    hovertemplate="%{x}<br>In " + sym + "%{y:,.0f}<extra></extra>")
        fig.add_bar(x=mo["Month"], y=mo["Money out"], name="Money out", marker=dict(color=ui.SPENT, cornerradius=4),
                    hovertemplate="%{x}<br>Out " + sym + "%{y:,.0f}<extra></extra>")
        ui.style(fig, 290, symbol=sym)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        st.markdown("### Where it went")
        cats = A.by_category(df).head(8)
        st.plotly_chart(ui.hbar(cats["category"], cats["Spent"], sym, money=m), width="stretch",
                        config={"displayModeBar": False})
    with right:
        st.markdown("### Flags & suggestions")
        fl = insights.build(df, full, db.budgets(), m)
        ui.flags(fl, limit=9)
        if len(fl) > 9:
            st.caption(f"+{len(fl) - 9} more on the Alerts page")

    st.markdown("### Month by month")
    st.caption("Click a month to see exactly where the money came from and went.")
    picked = _cashflow_table(cf, sym, df, key="ov_months")
    if picked:
        with st.container(border=True):
            _month_explainer(df, pd.Period(pd.Timestamp(picked), "M"))
    _invest_section(df, sym)


def _invest_section(df, sym):
    st.markdown("### Investments (kept separate)")
    plats = A.investments(df)
    if plats.empty:
        st.caption("No investment transactions found. Add your apps under Import & data → Settings → Your money sources.")
        return
    pick = st.pills("Platform", ["All"] + plats["Platform"].tolist(), default="All", key="inv_pick",
                    label_visibility="collapsed") or "All"
    t = A.invest_flow(df, None if pick == "All" else pick)
    money = ctx()["money"]

    def bold_total(row):
        return ["font-weight: 700; background-color: #f5f7fa" if row["Month"] == "Total" else "" for _ in row]
    sty = t.style.apply(bold_total, axis=1).format({c: money for c in ["Put in", "Taken out", "Net invested"]} |
                                                   {"Transactions": "{:.0f}"})
    st.dataframe(sty, hide_index=True, width="stretch", height=min(35 * (len(t) + 1) + 3, 460))
    st.caption("Put in = money sent to the platform · Taken out = money withdrawn back to your bank.")


def _cashflow_table(cf, sym, df=None, key="cf"):
    """Monthly table with a bold Total row. If df is given, adds biggest in/out per month and returns the clicked month."""
    money = ctx()["money"]
    cf = cf.copy()
    if df is not None:
        tops = A.month_tops(df).set_index("Month")
        cf["Biggest in"] = cf["Month"].map(lambda mth: f"{money(tops.loc[mth, 'Top in'])} · {tops.loc[mth, 'Top in from']}"
                                           if mth in tops.index and tops.loc[mth, "Top in"] else "")
        cf["Biggest out"] = cf["Month"].map(lambda mth: f"{money(tops.loc[mth, 'Top out'])} · {tops.loc[mth, 'Top out to']}"
                                            if mth in tops.index and tops.loc[mth, "Top out"] else "")

    def bold_total(row):
        return ["font-weight: 700; background-color: #f5f7fa" if row["Month"] == "Total" else "" for _ in row]
    fmt = {c: money for c in ["Money in", "Money out", "Net", "Salary", "Other income", "Spent"]}
    fmt["Savings rate"] = lambda v: "—" if pd.isna(v) else f"{v:.0%}"
    sty = cf.style.apply(bold_total, axis=1).format(fmt)
    h = min(35 * (len(cf) + 1) + 3, 560)
    if df is None:
        st.dataframe(sty, hide_index=True, width="stretch", height=h)
        return None
    ev = st.dataframe(sty, hide_index=True, width="stretch", height=h, on_select="rerun",
                      selection_mode="single-row", key=key)
    rows = ev.selection.rows if ev and ev.selection else []
    if rows and cf.iloc[rows[0]]["Month"] != "Total":
        return cf.iloc[rows[0]]["Month"]
    return None


def _month_explainer(df, month: pd.Period, full_page=False):
    c = ctx()
    m, sym = c["money"], c["sym"]
    d = A.month_detail(c["full"][c["full"]["account"].isin(c["accounts"])] if full_page else df, month)
    st.markdown(f"### {month.strftime('%B %Y')} explained")
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("**Where the money came from**")
        if d["sources"].empty:
            st.caption("No money in this month.")
        else:
            srcs = d["sources"].assign(Counted=d["sources"]["Counted"].map({True: "✅ counted", False: "➖ ignored"}))
            ui.table(srcs, money_cols=["Amount"], symbol=sym)
            st.caption("'Ignored' rows (investment withdrawals, own-account transfers, card payments) are "
                       "not counted as income. Wrong? Fix it in Transactions → Quick categorise → Money in.")
    with b:
        st.markdown("**Spending vs last month**")
        cat = d["categories"]
        if cat.empty:
            st.caption("No spending this month.")
        else:
            ui.table(cat.head(8), money_cols=["This month", "Last month", "Change"], symbol=sym)
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("**Biggest money in**")
        if len(d["top_in"]):
            ui.table(d["top_in"].drop(columns=["description"]).assign(
                Counted=d["top_in"]["Counted"].map({True: "✅", False: "➖"})),
                money_cols=["amount"], date_cols=["date"], symbol=sym)
    with b:
        st.markdown("**Biggest money out**")
        if len(d["top_out"]):
            ui.table(d["top_out"].drop(columns=["description"]).assign(
                Counted=d["top_out"]["Counted"].map({True: "✅", False: "➖"})),
                money_cols=["spend"], date_cols=["date"], symbol=sym)


# =============================================================== MONTHLY REVIEW
def month_review():
    c = _need_data()
    full = c["full"][c["full"]["account"].isin(c["accounts"])]
    m = c["money"]
    months = sorted(full["date"].dt.to_period("M").unique(), reverse=True)
    ui.header("Monthly review", "One month at a time: what came in, what went out, and what changed")
    month = st.pills("Month", months, default=months[0], format_func=lambda p: p.strftime("%b %y"),
                     key="mr_month", label_visibility="collapsed") or months[0]
    cur = full[full["date"].dt.to_period("M") == month]
    prev = full[full["date"].dt.to_period("M") == month - 1]
    cf = A.cashflow(cur).iloc[-1] if len(cur) else None
    pf = A.cashflow(prev).iloc[-1] if len(prev) else None

    def delta(col, good_up=True):
        if pf is None or cf is None:
            return ""
        dv = cf[col] - pf[col]
        arrow = "▲" if dv > 0 else "▼" if dv < 0 else "＝"
        return f"{arrow} {m(abs(dv))} vs last month"
    if cf is not None:
        inv = A.invest_flow(cur)
        ui.kpis([("Money in", m(cf["Money in"]), delta("Money in")), ("Money out", m(cf["Money out"]), delta("Money out")),
                 ("Salary", m(cf["Salary"]), delta("Salary")), ("Spent", m(cf["Spent"]), delta("Spent")),
                 ("Saved", m(cf["Net"]), ui.pct(cf["Savings rate"]) + " of income"),
                 ("Net invested", m(inv.iloc[-1]["Net invested"]) if len(inv) else m(0), "kept separate")])
    _month_explainer(None, month, full_page=True)
    st.markdown("### Flags for this month")
    ui.flags(insights.build(cur, full, db.budgets(), m), limit=6)


# =============================================================== SPENDING
def spending():
    c = _need_data()
    df, full, m, sym = c["df"], c["full"], c["money"], c["sym"]
    k = A.kpis(df, full)
    ui.header("Spending", c["label"])
    wk, we = A.weekday_weekend(df)
    ui.kpis([("Spent", m(k["spent"], True), ""), ("Avg / month", m(k["avg_monthly"]), ""),
             ("Avg / day", m(k["avg_daily"]), ""), ("Avg transaction", m(k["avg_txn"]), ""),
             ("Weekday / day", m(we.get("weekday", 0)), ""), ("Weekend / day", m(we.get("weekend", 0)), "")])
    t1, t2, t3, t4 = st.tabs(["Categories", "Trends", "Merchants", "Patterns"])

    with t1:
        cats = A.by_category(df)
        a, b = st.columns([1, 1.2], gap="large")
        a.plotly_chart(ui.hbar(cats["category"], cats["Spent"], sym, money=m), width="stretch",
                       config={"displayModeBar": False})
        with b:
            ui.table(cats, money_cols=["Spent", "Per month"], pct_cols=["Share"], symbol=sym)
        pick = st.selectbox("Drill into", cats["category"], key="drill")
        a, b = st.columns([1, 1.6], gap="large")
        sb = A.by_sub(df, pick)
        if len(sb) > 1:
            a.plotly_chart(ui.hbar(sb["sub"], sb["spend"], sym, color=ui.SERIES[2], money=m), width="stretch",
                           config={"displayModeBar": False})
        rows = A.spend_rows(df)
        rows = rows[rows["category"] == pick].sort_values("date", ascending=False)
        with (b if len(sb) > 1 else a):
            ui.table(rows[["date", "merchant", "spend", "mode", "account"]], money_cols=["spend"], date_cols=["date"],
                     symbol=sym, height=300)

    with t2:
        mo = A.monthly(df)
        st.markdown("### Monthly spending")
        fig = go.Figure(go.Bar(x=mo["month"], y=mo["Spent"], marker=dict(color=ui.SPENT, cornerradius=4),
                               customdata=mo["Spend change"].fillna(0) * 100,
                               hovertemplate="%{x|%b %Y}: " + sym + "%{y:,.0f}<br>%{customdata:+.0f}% vs prev<extra></extra>"))
        ui.style(fig, 260, legend=False, symbol=sym).update_xaxes(tickformat="%b %y", dtick="M1")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        st.markdown("### By category over time")
        cm = A.category_by_month(df, 6)
        order = cm.groupby("category")["spend"].sum().sort_values(ascending=False).index.tolist()
        order = [o for o in order if o != "Everything else"] + (["Everything else"] if "Everything else" in order else [])
        fig = px.bar(cm, x="month", y="spend", color="category", category_orders={"category": order},
                     color_discrete_map=ui.color_map(order))
        fig.update_traces(marker_line_color="white", marker_line_width=1.5,
                          hovertemplate="%{x|%b %Y}<br>%{fullData.name}: " + sym + "%{y:,.0f}<extra></extra>")
        ui.style(fig, 320, symbol=sym).update_xaxes(tickformat="%b %y", dtick="M1")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        a, b = st.columns(2, gap="large")
        with a:
            st.markdown("### What changed")
            per = st.segmented_control("Compare", ["Month", "Quarter"], default="Month", key="mv_per",
                                       label_visibility="collapsed")
            mv, prev, cur = A.movers(df, "Q" if per == "Quarter" else "M")
            if mv.empty:
                st.caption("Need two periods of data.")
            else:
                st.caption(f"{cur} vs {prev}")
                ui.table(mv, money_cols=["Previous", "Latest", "Change"], pct_cols=["Change %"], symbol=sym)
        with b:
            st.markdown("### Quarterly")
            ui.table(A.quarterly(df), money_cols=["Spent"], pct_cols=["Change"], symbol=sym)
            st.markdown("### Month on month")
            ui.table(mo[["month", "Spent", "Spend change"]].rename(columns={"Spend change": "Change"})
                     .assign(month=lambda x: x["month"].dt.strftime("%b %Y")),
                     money_cols=["Spent"], pct_cols=["Change"], symbol=sym)

    with t3:
        tm = A.top_merchants(df, 10)
        a, b = st.columns([1, 1.3], gap="large")
        a.plotly_chart(ui.hbar(tm["merchant"], tm["Spent"], sym, money=m), width="stretch",
                       config={"displayModeBar": False})
        with b:
            ui.table(tm[["merchant", "Category", "Spent", "Txns", "Per year", "Last"]],
                     money_cols=["Spent", "Per year"], date_cols=["Last"], symbol=sym)

    with t4:
        d = A.daily(df)
        st.markdown("### Daily spending")
        fig = go.Figure()
        fig.add_bar(x=d["date"], y=d["spend"], name="Daily", marker=dict(color="#c9dcf3"),
                    hovertemplate="%{x|%a %d %b}: " + sym + "%{y:,.0f}<extra></extra>")
        fig.add_scatter(x=d["date"], y=d["7-day avg"], name="7-day average", line=dict(color=ui.SERIES[0], width=2),
                        hovertemplate="7-day avg " + sym + "%{y:,.0f}<extra></extra>")
        ui.style(fig, 260, symbol=sym)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        a, b = st.columns(2, gap="large")
        with a:
            st.markdown("### Average spend by weekday")
            if len(wk):
                fig = go.Figure(go.Bar(x=wk["dow"], y=wk["spend"], marker=dict(
                    color=[ui.SERIES[1] if x in ("Sat", "Sun") else ui.SERIES[0] for x in wk["dow"]], cornerradius=4),
                    hovertemplate="%{x}: " + sym + "%{y:,.0f}<extra></extra>"))
                st.plotly_chart(ui.style(fig, 240, legend=False, symbol=sym), width="stretch",
                                config={"displayModeBar": False})
        with b:
            st.markdown("### Avoidable spending (wants)")
            s = A.spend_rows(df)
            w = s[s["category"].isin(C.DISCRETIONARY)]
            small = w[w["spend"] < w["spend"].quantile(.5)] if len(w) else w
            ui.kpis([("Wants / month", m(w["spend"].sum() / A.months_span(df)), "food, shopping, fun, travel"),
                     ("Small impulse buys", f"{len(small)}", f"{m(small['spend'].sum())} total")])
            ui.table(w.groupby("sub" if False else "category")["spend"].agg(["sum", "count"])
                     .rename(columns={"sum": "Spent", "count": "Txns"}).sort_values("Spent", ascending=False)
                     .reset_index(), money_cols=["Spent"], symbol=sym)


# =============================================================== CARDS
def cards():
    c = _need_data()
    df, m, sym = c["df"], c["money"], c["sym"]
    ui.header("Credit cards", c["label"])
    t = A.cards(df)
    if t.empty:
        ui.empty("No credit-card statements yet. Import one on Import & data — cards are detected automatically "
                 "(or set the type to 'Credit card' while importing).")
        return
    ui.kpis([("Card spend", m(t["Spent"].sum(), True), f"{len(t)} card(s)"),
             ("Fees + interest", m((t["Annual fee"] + t["Joining fee"] + t["Interest"] + t["Late fees"]
                                    + t["Other fees"]).sum()), ""),
             ("GST on fees", m(t["GST on fees"].sum()), ""), ("Forex", m(t["Forex"].sum()), ""),
             ("Cashback", m(t["Cashback"].sum()), ""), ("Net cost of cards", m(t["Net cost of card"].sum()), "")])
    st.markdown("### Compare cards")
    ui.table(t, money_cols=[x for x in t.columns if x not in ("Card", "Cost % of spend")],
             pct_cols=["Cost % of spend"], symbol=sym)
    pick = st.selectbox("Card", t["Card"])
    g = df[df["account"] == pick]
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("### Monthly spend")
        mo = A.monthly(g)
        fig = go.Figure(go.Bar(x=mo["month"], y=mo["Spent"], marker=dict(color=ui.SPENT, cornerradius=4),
                               hovertemplate="%{x|%b %Y}: " + sym + "%{y:,.0f}<extra></extra>"))
        st.plotly_chart(ui.style(fig, 260, legend=False, symbol=sym).update_xaxes(tickformat="%b %y"),
                        width="stretch", config={"displayModeBar": False})
    with b:
        st.markdown("### By category")
        cats = A.by_category(g).head(8)
        st.plotly_chart(ui.hbar(cats["category"], cats["Spent"], sym, money=m), width="stretch",
                        config={"displayModeBar": False})


# =============================================================== CHARGES & FOREX
def charges():
    c = _need_data()
    df, m, sym = c["df"], c["money"], c["sym"]
    ui.header("Charges, taxes & forex", c["label"] + " · money that bought you nothing")
    lk = A.leakage(df)
    tot = lambda cat: lk.loc[lk["category"] == cat, "Paid"].sum()
    gst = lk.loc[lk["Type"] == "GST on bank fees", "Paid"].sum()
    intl = A.international(df)
    intl_spend = -intl.loc[intl["category"] != "Forex", "amount"].sum()
    ui.kpis([("Total leakage", m(lk["Paid"].sum()), f"{m(lk['Paid'].sum() / A.months_span(df) * 12)}/yr pace"),
             ("Bank charges", m(tot("Bank Charges")), ""), ("GST on fees", m(gst), ""),
             ("Other taxes", m(tot("Taxes") - gst), "TDS, VAT, etc."), ("Forex fees", m(tot("Forex")), ""),
             ("Intl spend", m(intl_spend), f"{(intl['category'] != 'Forex').sum()} txns")])
    t1, t2 = st.tabs(["Charges & taxes", "International"])
    with t1:
        if lk.empty:
            ui.empty("No charges, taxes or forex fees found. 🎉")
        else:
            a, b = st.columns([1, 1.2], gap="large")
            lab = lk["Type"]
            a.plotly_chart(ui.hbar(lab, lk["Paid"], sym, color=ui.SERIES[7], money=m), width="stretch",
                           config={"displayModeBar": False})
            with b:
                st.markdown("### By bank / card")
                ui.table(A.leakage_by_account(df), money_cols=["Bank Charges", "Taxes", "Forex", "Total"], symbol=sym)
            st.markdown("### Every charge")
            rows = A.spend_rows(df)
            rows = rows[rows["category"].isin(C.LEAKAGE)].sort_values("date", ascending=False)
            ui.table(rows[["date", "merchant", "spend", "sub", "account"]], money_cols=["spend"],
                     date_cols=["date"], symbol=sym, height=320)
            st.caption("GST on fees is counted once under Taxes — never inside the fee itself.")
    with t2:
        if intl.empty:
            ui.empty("No international / foreign-currency transactions found.")
        else:
            a, b = st.columns(2, gap="large")
            with a:
                st.markdown("### By currency")
                ui.table(A.by_currency(df), money_cols=["Spent"], symbol=sym,
                         column_config={"Foreign": st.column_config.NumberColumn("Foreign amount", format="%,.2f")})
                st.caption("Country isn't in most statements — currency is used instead.")
            with b:
                st.markdown("### Monthly")
                im = intl.assign(month=intl["date"].dt.to_period("M").dt.to_timestamp(), v=-intl["amount"],
                                 kind=np.where(intl["category"] == "Forex", "Fees", "Spend"))
                im = im.groupby(["month", "kind"])["v"].sum().reset_index()
                fig = px.bar(im, x="month", y="v", color="kind",
                             color_discrete_map={"Spend": ui.SERIES[0], "Fees": ui.SERIES[7]})
                fig.update_traces(marker_line_color="white", marker_line_width=1.5)
                st.plotly_chart(ui.style(fig, 250, symbol=sym).update_xaxes(tickformat="%b %y"), width="stretch",
                                config={"displayModeBar": False})
            ui.table(intl.sort_values("date", ascending=False)[["date", "merchant", "amount", "currency",
                                                                 "fx_amount", "account"]],
                     money_cols=["amount"], date_cols=["date"], symbol=sym, height=300)


# =============================================================== RECURRING
def recurring():
    c = _need_data()
    full, m, sym = c["full"], c["money"], c["sym"]
    ui.header("Subscriptions & recurring", "Detected from all your data — works best with 3+ months")
    r = A.recurring(full[full["account"].isin(c["accounts"])])
    if r.empty:
        ui.empty("Nothing recurring detected yet.")
        return
    act = r[r["Status"] == "Active"]
    subs = act[act["Type"] == "Subscription"]
    bills = act[~act["Category"].isin(C.NEUTRAL)]
    ui.kpis([("Active recurring", f"{len(act)}", ""),
             ("Bills & subs / yr", m(bills["Per year"].sum(), True), "excl. card bills & SIPs"),
             ("Subscriptions / yr", m(subs["Per year"].sum()), f"{len(subs)} active"),
             ("Price increases", f"{int(act['Price up'].sum())}", ""),
             ("Worth reviewing", f"{int(act['Maybe forgotten'].sum())}", "silent auto-renewals")])
    types = st.pills("Type", sorted(r["Type"].unique()), selection_mode="multi", default=sorted(r["Type"].unique()),
                     label_visibility="collapsed")
    view = r[r["Type"].isin(types or [])]
    ui.table(view.drop(columns=["Price change"]), money_cols=["Amount", "Per year"],
             date_cols=["Last paid", "Next due"], symbol=sym,
             column_config={"Price up": st.column_config.CheckboxColumn("↑ Price"),
                            "Maybe forgotten": st.column_config.CheckboxColumn("Review?")})


# =============================================================== INCOME & SAVINGS
def income():
    c = _need_data()
    df, full, m, sym = c["df"], c["full"], c["money"], c["sym"]
    ui.header("Income & savings", c["label"])
    k = A.kpis(df, full)
    inc = A.income(df)
    by = inc.groupby("source")["amount"].sum()
    sal_m = inc[inc["source"] == "Salary"].groupby("month")["amount"].sum()
    mo = A.monthly(df)
    ui.kpis([("Received", m(k["received"], True), ""),
             ("Salary / month", m(sal_m.mean() if len(sal_m) else 0), f"{len(sal_m)} month(s)"),
             ("Other income", m(by.drop(["Salary", "Interest", "Cashback", "Refund"], errors="ignore").sum()), ""),
             ("Interest", m(by.get("Interest", 0)), ""),
             ("Cashback + refunds", m(by.get("Cashback", 0) + by.get("Refund", 0)), ""),
             ("Saved", m(k["net"], True), f"{ui.pct(k['rate'])} rate")])
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("### Money in by source")
        order = by.sort_values(ascending=False).index.tolist()
        fig = px.bar(inc, x="month", y="amount", color="source", category_orders={"source": order},
                     color_discrete_map=ui.color_map(order))
        fig.update_traces(marker_line_color="white", marker_line_width=1.5)
        st.plotly_chart(ui.style(fig, 280, symbol=sym).update_xaxes(tickformat="%b %y"), width="stretch",
                        config={"displayModeBar": False})
    with b:
        st.markdown("### Saved each month")
        fig = go.Figure(go.Bar(x=mo["month"], y=mo["Saved"], marker=dict(
            color=[ui.SERIES[0] if v >= 0 else ui.SERIES[7] for v in mo["Saved"]], cornerradius=4),
            customdata=mo["Savings rate"].fillna(0) * 100,
            hovertemplate="%{x|%b %Y}: " + sym + "%{y:,.0f} (%{customdata:.0f}%)<extra></extra>"))
        st.plotly_chart(ui.style(fig, 280, legend=False, symbol=sym).update_xaxes(tickformat="%b %y"),
                        width="stretch", config={"displayModeBar": False})
    st.markdown("### Cash flow by month")
    _cashflow_table(A.cashflow(df), sym)
    inv = A.investments(df)
    if not inv.empty:
        st.markdown("### Investment platforms")
        ui.table(inv, money_cols=["Put in", "Taken out", "Net invested"], date_cols=["Last"], symbol=sym)
    _invest_section(df, sym)
    st.markdown("### Financial years (Apr–Mar)")
    ui.table(A.fy_summary(full[full["account"].isin(c["accounts"])]),
             money_cols=["Received", "Spent", "Saved", "Leakage (fees, tax, forex)"], pct_cols=["Savings rate"],
             symbol=sym)


# =============================================================== BUDGET
def budget():
    c = _need_data()
    full, m, sym = c["full"], c["money"], c["sym"]
    ui.header("Budget", "Set limits per category — flags appear on the Overview when you're heading over")
    months = sorted(full["date"].dt.to_period("M").unique(), reverse=True)
    month = st.selectbox("Month", months, format_func=lambda p: p.strftime("%B %Y"))
    saved = db.budgets()
    b = saved or A.suggested_budgets(full)
    bs = A.budget_status(full, b, month)
    tot_b, tot_s = bs["Budget"].sum(), bs["Spent"].sum()
    target = float(db.get_setting("savings_target", 0) or 0)
    rec_m = A.received_rows(full[full["date"].dt.to_period("M") == month])["amount"].sum()
    ui.kpis([("Budget", m(tot_b), "suggested" if not saved else "your plan"), ("Spent", m(tot_s), month.strftime("%b")),
             ("Left", m(tot_b - tot_s), ""), ("Over budget", f"{int((bs['Status'] == 'Over').sum())}", "categories"),
             ("Savings this month", m(rec_m - tot_s), f"target {m(target)}" if target else "no target set")])
    if not saved:
        st.info("These budgets are suggested from your history (needs as-is, wants −10%). Edit and save to make them yours.")
    a, b2 = st.columns([1.3, 1], gap="large")
    with a:
        st.markdown("### Plan vs actual")
        show = bs[bs["Budget"] > 0].copy()
        if len(show):
            fig = go.Figure()
            fig.add_bar(y=show["Category"], x=show["Budget"], orientation="h", name="Budget",
                        marker=dict(color="#e3e8ee", cornerradius=4),
                        hovertemplate="%{y} budget " + sym + "%{x:,.0f}<extra></extra>")
            fig.add_bar(y=show["Category"], x=show["Spent"], orientation="h", name="Spent", width=0.4,
                        marker=dict(color=[ui.SERIES[7] if s == "Over" else ui.SERIES[3] if s.startswith("On track")
                                           else ui.SERIES[0] for s in show["Status"]], cornerradius=4),
                        hovertemplate="%{y} spent " + sym + "%{x:,.0f}<extra></extra>")
            ui.style(fig, 30 * len(show) + 60, symbol=sym).update_layout(barmode="overlay")
            fig.update_yaxes(tickprefix="", gridcolor="rgba(0,0,0,0)")
            fig.update_xaxes(tickprefix=sym, separatethousands=True, gridcolor=ui.GRID)
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption("Bar colour: blue on track · amber heading over · red over")
    with b2:
        st.markdown("### Edit budgets")
        cats = [x for x in db.all_categories() if x not in C.NEUTRAL | {"Income", "Transfers"}]
        ed = pd.DataFrame({"Category": cats, "Budget": [b.get(x, 0.0) for x in cats],
                           "Usual": [bs.set_index("Category")["Usual"].get(x, 0) for x in cats]})
        ed = st.data_editor(ed, hide_index=True, width="stretch", height=380, disabled=["Category", "Usual"],
                            column_config={"Budget": st.column_config.NumberColumn(format=f"{sym}%,.0f", min_value=0),
                                           "Usual": st.column_config.NumberColumn("Usual / mo", format=f"{sym}%,.0f")})
        tgt = st.number_input("Monthly savings target", value=target, min_value=0.0, step=1000.0)
        if st.button("Save budgets", type="primary", width="stretch"):
            db.set_budgets(dict(zip(ed["Category"], ed["Budget"])))
            db.set_setting("savings_target", tgt)
            st.toast("Budgets saved")
            st.rerun()
    st.markdown("### Details")
    ui.table(bs, money_cols=["Budget", "Spent", "Left", "Projected", "Usual"], pct_cols=["Used"], symbol=sym)
    nw = A.needs_wants(full)
    if nw["income"] > 0:
        st.markdown("### 50 / 30 / 20 check (monthly average)")
        ui.kpis([("Needs", m(nw["needs"]), f"{nw['needs'] / nw['income']:.0%} of income · target 50%"),
                 ("Wants", m(nw["wants"]), f"{nw['wants'] / nw['income']:.0%} · target 30%"),
                 ("Saved", m(nw["saved"]), f"{nw['saved'] / nw['income']:.0%} · target 20%")])


# =============================================================== ALERTS
def alerts():
    c = _need_data()
    df, full, m, sym = c["df"], c["full"], c["money"], c["sym"]
    ui.header("Alerts & suggestions", c["label"])
    fl = insights.build(df, full, db.budgets(), m)
    a, b = st.columns([1, 1.4], gap="large")
    with a:
        ui.flags(fl)
    with b:
        st.markdown("### Possible duplicates")
        d = A.duplicates(df)
        if d.empty:
            st.caption("None found.")
        else:
            ui.table(d[["date", "merchant", "amount", "category", "mode"]], money_cols=["amount"], date_cols=["date"],
                     symbol=sym)
        st.markdown("### Unusual transactions")
        an = A.anomalies(df)
        if an.empty:
            st.caption("Nothing unusual.")
        else:
            ui.table(an[["date", "merchant", "amount", "category", "Why"]], money_cols=["amount"], date_cols=["date"],
                     symbol=sym)


# =============================================================== ASK
def ask():
    c = _need_data()
    df, full, m, sym = c["df"], c["full"], c["money"], c["sym"]
    ui.header("Ask", "Answers come straight from your transactions — click one or type your own")
    cols = st.columns(4)
    picked = None
    for i, ex in enumerate(Q.EXAMPLES[:8]):
        if cols[i % 4].button(ex, key=f"ex{i}", width="stretch"):
            picked = ex
    st.session_state.setdefault("qa", [])
    q = st.chat_input("e.g. How much did I spend on Swiggy in October?") or picked
    if q:
        ans = Q.answer(q, full[full["account"].isin(c["accounts"])], m)
        ai_text = None
        eng, model = db.get_setting("ai_engine", "Off"), db.get_setting("ai_model")
        if eng != "Off" and model:
            try:
                facts = ans.text + ("\n\n" + ans.table.head(15).to_csv(index=False) if ans.table is not None else "")
                ai_text = AI.chat(eng, AI.BACKENDS[eng], model, [
                    {"role": "system", "content": AI.EXPLAIN_PROMPT},
                    {"role": "user", "content": f"Question: {q}\n\nComputed facts:\n{facts}"}])
            except Exception:
                ai_text = None
        st.session_state.qa.insert(0, (q, ans, ai_text))
    for q, ans, ai_text in st.session_state.qa[:6]:
        with st.container(border=True):
            st.markdown(f"**{q}**")
            st.markdown(ans.text)
            if ai_text:
                st.markdown(f"<div class='sub'>🤖 {ai_text}</div>", unsafe_allow_html=True)
            if ans.table is not None and len(ans.table):
                t = ans.table.copy()
                mc = [x for x in t.columns if t[x].dtype.kind in "fi" and x not in ("Txns", "Times", "Paid #")]
                ui.table(t, money_cols=[x for x in mc if "%" not in str(x) and "rate" not in str(x).lower()],
                         pct_cols=[x for x in t.columns if "%" in str(x) or "rate" in str(x).lower()], symbol=sym)
            if ans.rows is not None and len(ans.rows):
                with st.expander(f"Show the {len(ans.rows)} transactions behind this"):
                    ui.table(ans.rows, money_cols=["amount"], date_cols=["date"], symbol=sym, height=300)


# =============================================================== CALCULATOR
def calculator():
    c = ctx()
    m, sym = c["money"], c["sym"]
    ui.header("Calculator")
    t0, t1, t2, t3, t4, t5 = st.tabs(["Quick", "EMI / loan", "SIP & goals", "FD / lump sum", "Forex cost",
                                      "What-if (your data)"])
    with t0:
        st.session_state.setdefault("calc_hist", [])
        e = st.text_input("Type a calculation", placeholder="e.g. 12,500 * 12   ·   45000 + 18%   ·   18% of 2.5L   ·   "
                          "(1200 + 649) * 12", key="calc_in")
        if e:
            try:
                v = K.safe_eval(e)
                st.markdown(f"<div class='kpi'><div class='l'>{e}</div><div class='v'>{v:,.2f}</div>"
                            f"<div class='s'>{m(v)}</div></div>", unsafe_allow_html=True)
                if not st.session_state.calc_hist or st.session_state.calc_hist[0][0] != e:
                    st.session_state.calc_hist.insert(0, (e, v))
            except Exception as ex:
                st.error(f"Can't calculate that: {ex}")
        if st.session_state.calc_hist:
            st.caption("History")
            for e2, v2 in st.session_state.calc_hist[:8]:
                st.markdown(f"`{e2}` = **{v2:,.2f}**")
        st.caption("Supports + − * / ^ ( ),  %,  'x% of y',  k (thousand), L (lakh), Cr (crore)")
    with t1:
        a, b = st.columns([1, 1.5], gap="large")
        with a:
            p = st.number_input("Loan amount", value=1000000.0, step=50000.0, min_value=0.0)
            r = st.number_input("Interest rate (% per year)", value=9.0, step=0.25, min_value=0.0)
            n = st.number_input("Tenure (months)", value=60, step=6, min_value=1)
        e = K.emi(p, r, int(n))
        am = K.amortization(p, r, int(n))
        with b:
            ui.kpis([("EMI", m(e), "per month"), ("Total interest", m(am["Interest"].sum()), ""),
                     ("Total paid", m(e * n), "")])
            yr = am.assign(Year=(am["Month"] - 1) // 12 + 1).groupby("Year")[["Principal", "Interest"]].sum().reset_index()
            fig = go.Figure()
            fig.add_bar(x=yr["Year"], y=yr["Principal"], name="Principal", marker_color=ui.SERIES[0])
            fig.add_bar(x=yr["Year"], y=yr["Interest"], name="Interest", marker_color=ui.SERIES[1])
            fig.update_traces(marker_line_color="white", marker_line_width=1.5)
            st.plotly_chart(ui.style(fig, 240, symbol=sym).update_layout(barmode="stack")
                            .update_xaxes(title="Year", dtick=1), width="stretch", config={"displayModeBar": False})
    with t2:
        a, b = st.columns([1, 1.5], gap="large")
        with a:
            mode = st.radio("I want to", ["See what my SIP grows to", "Find the SIP for a goal"], label_visibility="collapsed")
            r = st.number_input("Expected return (% per year)", value=12.0, step=0.5, key="sip_r")
            yrs = st.number_input("Years", value=10, min_value=1, max_value=50, key="sip_y")
            if mode.startswith("See"):
                amt = st.number_input("Monthly SIP", value=10000.0, step=1000.0)
                su = st.number_input("Yearly step-up (%)", value=0.0, step=5.0)
            else:
                goal = st.number_input("Goal amount", value=5000000.0, step=100000.0)
        with b:
            if mode.startswith("See"):
                fv, inv, tbl = K.sip_fv(amt, r, yrs, su)
                ui.kpis([("Future value", m(fv, True), ""), ("You invest", m(inv, True), ""),
                         ("Gains", m(fv - inv, True), f"{(fv / inv - 1):.0%}" if inv else "")])
                fig = go.Figure()
                fig.add_scatter(x=tbl["Year"], y=tbl["Value"], name="Value", line=dict(color=ui.SERIES[0], width=2))
                fig.add_scatter(x=tbl["Year"], y=tbl["Invested"], name="Invested", line=dict(color=ui.GREY, width=2))
                st.plotly_chart(ui.style(fig, 240, symbol=sym).update_xaxes(title="Year"), width="stretch",
                                config={"displayModeBar": False})
            else:
                need = K.sip_needed(goal, r, yrs)
                ui.kpis([("Monthly SIP needed", m(need), ""), ("You invest", m(need * yrs * 12, True), ""),
                         ("Gains", m(goal - need * yrs * 12, True), "")])
    with t3:
        a, b = st.columns([1, 1.5], gap="large")
        with a:
            amt = st.number_input("Amount", value=100000.0, step=10000.0, key="fd_a")
            r = st.number_input("Rate (% per year)", value=7.0, step=0.25, key="fd_r")
            yrs = st.number_input("Years", value=5.0, step=1.0, key="fd_y")
            comp = st.selectbox("Compounding", ["Quarterly (FD)", "Monthly", "Yearly"])
        fv = K.lumpsum_fv(amt, r, yrs, {"Quarterly (FD)": 4, "Monthly": 12, "Yearly": 1}[comp])
        with b:
            ui.kpis([("Maturity value", m(fv), ""), ("Interest earned", m(fv - amt), ""),
                     ("Effective yearly", f"{((fv / amt) ** (1 / yrs) - 1):.2%}" if amt and yrs else "—", "")])
    with t4:
        a, b = st.columns([1, 1.5], gap="large")
        with a:
            fa = st.number_input("Amount in foreign currency", value=100.0, step=10.0)
            rate = st.number_input(f"Exchange rate (1 unit = {sym}?)", value=85.0, step=0.5)
            mk = st.number_input("Card markup (%)", value=3.5, step=0.5)
            gst = st.number_input("GST on markup (%)", value=18.0, step=1.0)
        fc = K.forex_cost(fa, rate, mk, gst)
        with b:
            ui.kpis([("You actually pay", m(fc["total"]), ""), ("Markup", m(fc["markup"]), ""),
                     ("GST on markup", m(fc["gst"]), ""), ("Extra cost", f"{(fc['total'] / fc['base'] - 1):.2%}"
                                                            if fc["base"] else "—", "vs market rate")])
            st.caption("Rates aren't fetched online (privacy) — enter today's rate yourself.")
    with t5:
        full = c["full"]
        if full.empty:
            ui.empty("Import a statement to run what-ifs on your own spending.")
        else:
            cats = A.by_category(full)
            a, b = st.columns([1, 1.5], gap="large")
            with a:
                pick = st.multiselect("Cut spending on", cats["category"],
                                      default=[x for x in cats["category"] if x in C.DISCRETIONARY][:2])
                cut = st.slider("Cut by", 5, 100, 25, step=5, format="%d%%")
                r = st.number_input("Invest the savings at (% per year)", value=12.0, step=0.5, key="wi_r")
                yrs = st.number_input("For how many years", value=10, min_value=1, max_value=40, key="wi_y")
            base = cats.set_index("category").loc[pick, "Per month"].sum() if pick else 0
            save = base * cut / 100
            fv, inv, _ = K.sip_fv(save, r, yrs)
            with b:
                ui.kpis([("You spend now", m(base), "per month on these"), ("Save / month", m(save), ""),
                         ("Save / year", m(save * 12), ""), (f"Worth in {yrs} yrs", m(fv, True), f"at {r:.0f}%")])
                k = A.kpis(full)
                if k["received"] > 0:
                    nr = (k["net"] + save * A.months_span(full)) / k["received"]
                    st.markdown(f"Your savings rate would go from **{ui.pct(k['rate'])}** to **{ui.pct(nr)}**.")


# =============================================================== TRANSACTIONS
def transactions():
    c = _need_data()
    df, full, m, sym = c["df"], c["full"], c["money"], c["sym"]
    ui.header("Transactions", "Fix a category once — every payment to that payee follows automatically")
    cats = db.all_categories()
    tq, tl = st.tabs(["⚡ Quick categorise by payee", "All transactions"])

    with tq:
        st.caption("Each payee / payer appears once. Pick a category, press Save — all their past and future "
                   "transactions follow.")
        x1, x2 = st.columns([1, 1])
        direction = x1.segmented_control("Direction", ["Money out (payees)", "Money in (payers)"],
                                         default="Money out (payees)", key="qc_dir", label_visibility="collapsed")
        only = x2.segmented_control("Show", ["Needs review", "All"], default="Needs review", key="qc_show",
                                    label_visibility="collapsed")
        incoming = direction == "Money in (payers)"
        if incoming:
            st.caption("Tip: money from your own other accounts → **Self Transfer** (ignored). Salary → **Income** "
                       "with label *Salary*. Friends paying you back → **Transfers**.")
        base = df[df["amount"] > 0] if incoming else df[df["amount"] < 0]
        if only != "All":
            review = ["Other", "Transfers"] + (["Income"] if incoming else [])
            base = base[base["category"].isin(review) & ~((base["category"] == "Income") & (base["sub"] == "Salary"))]
        if base.empty:
            ui.empty("Nothing left to review. 🎉")
        else:
            g = (base.assign(v=base["amount"].abs()).groupby("merchant")
                 .agg(Count=("v", "size"), Total=("v", "sum"), Typical=("v", "median"),
                      Last=("date", "max"), category=("category", lambda x: x.mode().iat[0]),
                      sub=("sub", lambda x: x.mode().iat[0]), Example=("description", "first"))
                 .sort_values("Total", ascending=False).reset_index())
            qe = st.data_editor(g, hide_index=True, width="stretch", height=440, key=f"qc_ed_{int(incoming)}",
                                disabled=["merchant", "Count", "Total", "Typical", "Last", "Example"],
                                column_config={
                                    "merchant": st.column_config.TextColumn("Payer" if incoming else "Payee"),
                                    "Total": st.column_config.NumberColumn(format=f"{sym}%,.0f"),
                                    "Typical": st.column_config.NumberColumn(format=f"{sym}%,.0f"),
                                    "Last": st.column_config.DateColumn(format="DD MMM YY"),
                                    "category": st.column_config.SelectboxColumn("Category", options=cats, required=True),
                                    "sub": st.column_config.TextColumn("Label (optional)",
                                                                       help="e.g. Salary, Friend, Maid, Gym, Family"),
                                    "Example": st.column_config.TextColumn("Example description", width="small")})
            chg = qe[(qe["category"] != g["category"]) | (qe["sub"].fillna("") != g["sub"].fillna(""))]
            if st.button(f"Save {len(chg)} change(s)" if len(chg) else "No changes", type="primary",
                         disabled=chg.empty, key="qc_save"):
                for r in chg.itertuples():
                    db.set_rule(("mi:" if incoming else "m:") + str(r.merchant).lower(), r.category, r.sub or "")
                db.recategorize()
                st.toast(f"Saved {len(chg)} change(s)")
                st.rerun()

    with tl:
        a, b, cc, d = st.columns([2, 1.3, 1.3, 1])
        q = a.text_input("Search", placeholder="payee, description, amount…", label_visibility="collapsed")
        fc = b.multiselect("Category", cats, placeholder="All categories", label_visibility="collapsed")
        fd = cc.segmented_control("Direction", ["All", "Money out", "Money in"], default="All",
                                  label_visibility="collapsed")
        view = df
        if q:
            view = view[view["description"].str.contains(q, case=False, regex=False) |
                        view["merchant"].str.contains(q, case=False, regex=False) |
                        view["note"].str.contains(q, case=False, regex=False) |
                        view["amount"].abs().astype(str).str.startswith(q.replace(",", ""))]
        if fc:
            view = view[view["category"].isin(fc)]
        if fd == "Money out":
            view = view[view["amount"] < 0]
        elif fd == "Money in":
            view = view[view["amount"] > 0]
        d.metric("Rows", f"{len(view):,}", label_visibility="collapsed")
        view = view.sort_values("date", ascending=False)
        ed = st.data_editor(view[["id", "date", "merchant", "amount", "category", "sub", "note", "mode", "description"]],
                            hide_index=True, width="stretch", height=480, key="tx_ed",
                            disabled=["id", "date", "amount", "mode", "description"],
                            column_config={"id": None, "date": st.column_config.DateColumn("Date", format="DD MMM YY"),
                                           "merchant": st.column_config.TextColumn("Payee"),
                                           "category": st.column_config.SelectboxColumn("Category", options=cats,
                                                                                        required=True),
                                           "sub": st.column_config.TextColumn("Label"),
                                           "note": st.column_config.TextColumn("Note", help="Anything you want to remember"),
                                           "mode": st.column_config.TextColumn("Via"),
                                           "description": st.column_config.TextColumn("Full description", width="small"),
                                           "amount": st.column_config.NumberColumn("Amount", format=f"{sym}%,.2f")})
        orig = view.set_index("id")
        noted = ed[ed["note"].fillna("").values != orig.loc[ed["id"], "note"].fillna("").values]
        changed = ed[(ed["category"].values != orig.loc[ed["id"], "category"].values) |
                     (ed["sub"].fillna("").values != orig.loc[ed["id"], "sub"].fillna("").values) |
                     (ed["merchant"].values != orig.loc[ed["id"], "merchant"].values)]
        x1, x2, x3 = st.columns([1.3, 1, 1])
        remember = x2.toggle("Apply to same payee", value=True)
        n = len(changed) + len(noted)
        if x1.button(f"Save {n} change(s)" if n else "No changes", type="primary", disabled=n == 0, width="stretch"):
            if len(noted):
                db.save_notes(noted[["id", "note"]])
            if len(changed):
                db.save_edits(changed[["id", "category", "sub", "merchant"]], remember=remember)
            st.toast(f"Saved {n} change(s)")
            st.rerun()
    exp = full[full["account"].isin(c["accounts"])].drop(columns=["manual", "statement_id"], errors="ignore")
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        exp.to_excel(xw, sheet_name="Transactions", index=False)
        A.by_category(df).to_excel(xw, sheet_name="Categories", index=False)
        A.monthly(df).to_excel(xw, sheet_name="Monthly", index=False)
        A.recurring(full).to_excel(xw, sheet_name="Recurring", index=False)
        A.leakage(df).to_excel(xw, sheet_name="Charges", index=False)
    st.download_button("⬇️ Export to Excel", buf.getvalue(), "localledger-export.xlsx")



# =============================================================== IMPORT & DATA
def data():
    c = ctx()
    ui.header("Import & data", "Everything is stored only in data/ledger.db on this computer")
    t1, t2, t3 = st.tabs(["Import", "Statements", "Backup, security & AI"])
    ss = st.session_state
    with t1:
        ss.setdefault("up_key", 0)
        for msg in ss.pop("import_msg", []):
            st.success(msg)
        a, b, cc = st.columns([2.2, 1, 1])
        files = a.file_uploader("Statements (PDF, CSV, Excel)", type=["pdf", "csv", "xlsx", "xls", "txt"],
                                accept_multiple_files=True, key=f"up{ss.up_key}")
        pw = b.text_input("PDF password", type="password", help="Indian banks: often DOB, customer ID or "
                          "name+DOB. Case-sensitive.")
        us = b.toggle("US dates (MM/DD)", value=False)
        if cc.button("Load sample data", width="stretch"):
            for nm, data_ in (("sample-bank.csv", sample_statement_csv()), ("sample-credit-card.csv", sample_card_csv())):
                h = db.file_hash(data_)
                if not db.find_statement(h):
                    d, meta = P.parse_statement(nm, data_)
                    meta.update({"bank": "Sample Bank", "account": "Sample " + ("Card ••9876" if "card" in nm else "A/c ••4321"),
                                 "kind": "Credit card" if "card" in nm else "Bank account"})
                    d = C.categorize(d.assign(merchant=d["description"].map(C.merchant_of)), db.get_rules())
                    db.add_statement(meta, d, h, nm)
            st.toast("Sample data loaded")
            st.rerun()
        if files:
            rules = db.get_rules()
            ready = []
            for f in files:
                data_ = f.getvalue()
                h = db.file_hash(data_)
                with st.container(border=True):
                    dup = db.find_statement(h)
                    if dup:
                        st.warning(f"**{f.name}** was already imported on {dup[2][:10]} — skipped.")
                        continue
                    try:
                        d, meta = P.parse_statement(f.name, data_, pw, dayfirst=not us)
                    except P.StatementError as e:
                        st.error(f"**{f.name}** — {e}")
                        continue
                    d = C.categorize(d.assign(merchant=d["description"].map(C.merchant_of)), rules)
                    x1, x2, x3 = st.columns([1.6, 1, 1.4])
                    x1.markdown(f"**{f.name}**  \n{len(d)} transactions · {meta['start']:%d %b %Y} – "
                                f"{meta['end']:%d %b %Y}")
                    meta["account"] = x2.text_input("Account name", meta["account"], key=f"acc{h}")
                    meta["kind"] = x3.segmented_control("Type", ["Bank account", "Credit card"], default=meta["kind"],
                                                        key=f"kind{h}") or meta["kind"]
                    ed = st.data_editor(d[["date", "description", "amount", "category"]], hide_index=True,
                                        width="stretch", height=230, key=f"pv{h}", num_rows="dynamic",
                                        column_config={"category": st.column_config.SelectboxColumn(
                                            options=db.all_categories()),
                                            "date": st.column_config.DateColumn(format="DD MMM YYYY"),
                                            "amount": st.column_config.NumberColumn(format="%,.2f")})
                    st.caption(f"In {c['money'](d.loc[d.amount > 0, 'amount'].sum())} · "
                               f"Out {c['money'](-d.loc[d.amount < 0, 'amount'].sum())} · fix anything wrong above, "
                               f"then import")
                    ready.append((f.name, h, d, meta, ed))
            if ready and st.button(f"Import {len(ready)} statement(s)", type="primary"):
                msgs = []
                for name, h, d, meta, ed in ready:
                    ed = ed.dropna(subset=["date", "amount"]).copy()
                    ed["date"] = pd.to_datetime(ed["date"])
                    base = d.reindex(ed.index)
                    new = ed.assign(balance=base["balance"], merchant=ed["description"].map(C.merchant_of))
                    recat = C.categorize(new, rules)
                    changed_cat = ed["category"].ne(base["category"]) & ed["category"].notna()
                    recat.loc[changed_cat, "category"] = ed.loc[changed_cat, "category"]
                    recat.loc[changed_cat, "sub"] = ""
                    recat["manual"] = changed_cat.astype(int)
                    ins, skip = db.add_statement(meta, recat, h, name)
                    msgs.append(f"{meta['account']}: {ins} added" + (f", {skip} already stored" if skip else ""))
                ss.up_key += 1
                ss.import_msg = msgs
                st.rerun()
        else:
            st.caption("Tip: CSV/Excel exports are the most accurate. You can review and fix rows before importing.")
    with t2:
        s = db.statements()
        if s.empty:
            ui.empty("No statements imported yet.")
        else:
            ui.table(s.drop(columns=["id"]), date_cols=[])
            pick = st.selectbox("Delete a statement", s["id"], index=None, placeholder="Choose…",
                                format_func=lambda i: f"{s.set_index('id').loc[i, 'account']} · "
                                                      f"{s.set_index('id').loc[i, 'period_start']} → "
                                                      f"{s.set_index('id').loc[i, 'period_end']}")
            if pick and st.button("Delete this statement and its transactions"):
                db.delete_statement(int(pick))
                st.rerun()
    with t3:
        a, b = st.columns(2, gap="large")
        with a:
            st.caption("Categories, salary & investment sources, rules and display options are on the "
                       "Customise page.")
            st.markdown("### Local AI (optional)")
            eng = st.selectbox("Engine", ["Off", "Ollama", "LM Studio"],
                               index=["Off", "Ollama", "LM Studio"].index(db.get_setting("ai_engine", "Off")))
            model = None
            if eng != "Off":
                models = AI.list_models(eng, AI.BACKENDS[eng])
                if models:
                    cur = db.get_setting("ai_model")
                    model = st.selectbox("Model", models, index=models.index(cur) if cur in models else 0)
                else:
                    st.caption(f"{eng} isn't running on this computer. Only needed for nicer wording on Ask.")
            if st.button("Save AI settings", type="primary"):
                db.set_setting("ai_engine", eng)
                db.set_setting("ai_model", model)
                st.toast("Saved")
                st.rerun()
            st.markdown("### App password")
            p1 = st.text_input("New password (leave empty to remove)", type="password", key="np")
            if st.button("Set password" if p1 else "Remove password"):
                db.set_password(p1 or None)
                st.toast("Password updated")
        with b:
            st.markdown("### Backup")
            st.download_button("Download backup (.db)", db.backup_bytes(),
                               f"localledger-backup-{pd.Timestamp.today():%Y%m%d}.db", width="stretch")
            up = st.file_uploader("Restore from backup", type=["db"])
            if up and st.button("Restore (replaces current data)"):
                try:
                    db.restore(up.getvalue())
                    st.toast("Restored")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))
            st.markdown("### Delete everything")
            conf = st.text_input("Type DELETE to confirm", key="del_conf")
            if st.button("Delete all financial data", disabled=conf != "DELETE"):
                db.delete_all()
                st.toast("All data deleted")
                st.rerun()


# =============================================================== CUSTOMISE
def customise():
    c = ctx()
    full, m, sym = c["full"], c["money"], c["sym"]
    ui.header("Customise", "Make the app match how you think about your money")
    t1, t2, t3, t4 = st.tabs(["Categories", "Salary & investments", "Rules", "Display"])

    # ---------- categories
    with t1:
        st.caption("Need = essential · Want = optional (used for 'avoidable spending' tips and 50/30/20) · "
                   "Not spending = money moving around (investments, own transfers) — excluded from totals.")
        types = db.get_cat_types()
        usage = A.spend_rows(full).groupby("category")["spend"].sum() / A.months_span(full) if not full.empty else pd.Series()
        cnt = full.groupby("category").size() if not full.empty else pd.Series()
        custom = set(db.custom_categories())
        tbl = pd.DataFrame({"Category": list(types), "Type": list(types.values()),
                            "Per month": [usage.get(k, 0) for k in types], "Transactions": [int(cnt.get(k, 0)) for k in types],
                            "Yours": [k in custom for k in types]})
        ed = st.data_editor(tbl, hide_index=True, width="stretch", height=430, key="cat_types",
                            disabled=["Category", "Per month", "Transactions", "Yours"],
                            column_config={"Type": st.column_config.SelectboxColumn(options=db.TYPES, required=True),
                                           "Per month": st.column_config.NumberColumn(format=f"{sym}%,.0f"),
                                           "Yours": st.column_config.CheckboxColumn("Custom")})
        if st.button("Save category types", type="primary", disabled=ed["Type"].equals(tbl["Type"])):
            db.set_cat_types(dict(zip(ed["Category"], ed["Type"])))
            st.toast("Saved")
            st.rerun()
        st.markdown("### Add a category")
        a, b, cc = st.columns([2, 1, 1])
        name = a.text_input("Name", placeholder="e.g. Pets, Family support, Side business", key="newcat",
                            label_visibility="collapsed")
        typ = b.selectbox("Type", db.TYPES, key="newcat_t", label_visibility="collapsed")
        if cc.button("Add", width="stretch", disabled=not name.strip()):
            if name.strip() in types:
                st.warning("That category already exists.")
            else:
                db.add_category(name)
                t = db.get_cat_types()
                t[name.strip()] = typ
                db.set_cat_types(t)
                st.toast(f"Added {name}")
                st.rerun()
        if custom:
            st.markdown("### Rename or delete your categories")
            a, b, cc, d = st.columns([1.5, 1.5, 1, 1])
            pick = a.selectbox("Category", sorted(custom), key="rc_pick", label_visibility="collapsed")
            newn = b.text_input("New name", key="rc_new", placeholder="New name", label_visibility="collapsed")
            if cc.button("Rename", width="stretch", disabled=not newn.strip()):
                db.rename_category(pick, newn)
                st.rerun()
            if d.button("Delete", width="stretch"):
                db.delete_category(pick)
                st.toast(f"Deleted {pick} — its transactions moved back to automatic categories")
                st.rerun()

    # ---------- salary & investments
    with t2:
        a, b = st.columns(2, gap="large")
        with a:
            st.markdown("### Salary comes from")
            sal_kw = st.text_input("Comma-separated words found in your salary credits",
                                   db.get_setting("salary_kw", db.DEFAULT_SALARY), key="sal_kw")
            rx = C.keyword_regex(sal_kw)
            hits = full[(full["amount"] > 0) & full["description"].str.lower().str.contains(rx)] if rx is not None \
                and not full.empty else full.iloc[0:0]
            st.caption(f"Matches **{len(hits)}** money-in transactions · {m(hits['amount'].sum()) if len(hits) else m(0)}")
            if len(hits):
                ui.table(hits.sort_values("date", ascending=False)[["date", "amount", "description"]].head(12),
                         money_cols=["amount"], date_cols=["date"], symbol=sym, height=260)
            else:
                st.info("Nothing matches yet. Open Transactions → All transactions → Money in, find your salary "
                        "credit, and copy a distinctive word from its description here (e.g. TDFS3).")
        with b:
            st.markdown("### Investment apps & funds")
            inv_kw = st.text_input("Money to/from these is investing — never spending or income",
                                   db.get_setting("invest_kw", db.DEFAULT_INVEST), key="inv_kw")
            rx2 = C.keyword_regex(inv_kw)
            hits2 = full[full["description"].str.lower().str.contains(rx2)] if rx2 is not None and not full.empty \
                else full.iloc[0:0]
            st.caption(f"Matches **{len(hits2)}** transactions · in {m(hits2.loc[hits2.amount > 0, 'amount'].sum())} · "
                       f"out {m(-hits2.loc[hits2.amount < 0, 'amount'].sum())}" if len(hits2) else "Matches 0 transactions")
            if len(hits2):
                ui.table(hits2.sort_values("date", ascending=False)[["date", "amount", "description"]].head(12),
                         money_cols=["amount"], date_cols=["date"], symbol=sym, height=260)
        st.markdown("### My own accounts")
        own = st.text_input("Your name as it appears on transfers between your own accounts (comma-separated)",
                            db.get_setting("self_names", ""), placeholder="e.g. Shubham Mehta, S Mehta", key="self_names")
        names = [n.strip() for n in own.split(",") if len(n.strip()) >= 5]
        if names and not full.empty:
            import re as _re
            rx3 = _re.compile("(?:" + "|".join(r"\s*".join(map(_re.escape, n.lower().split())) for n in names) + ")")
            h3 = full[full["description"].str.lower().str.contains(rx3)]
            st.caption(f"Matches **{len(h3)}** transactions (in {m(h3.loc[h3.amount > 0, 'amount'].sum())} · "
                       f"out {m(-h3.loc[h3.amount < 0, 'amount'].sum())}) — these become **Self Transfer** and are ignored.")
            if len(h3):
                ui.table(h3.sort_values("date", ascending=False)[["date", "amount", "description"]].head(8),
                         money_cols=["amount"], date_cols=["date"], symbol=sym, height=220)
        if st.button("Save & re-categorise", type="primary", key="save_src"):
            db.set_setting("salary_kw", sal_kw)
            db.set_setting("invest_kw", inv_kw)
            db.set_setting("self_names", own)
            db.recategorize()
            st.toast("Saved — all transactions re-categorised")
            st.rerun()
        st.caption("Transactions you edited by hand keep your choice.")

    # ---------- rules
    with t3:
        a, b = st.columns([1, 1.4], gap="large")
        cats = db.all_categories()
        with a:
            st.markdown("### New rule")
            kw = st.text_input("If the description contains", placeholder="e.g. RAMESH KUMAR", key="rule_kw")
            r1, r2 = st.columns(2)
            rc = r1.selectbox("Category", cats, key="rule_cat")
            rs = r2.text_input("Label (optional)", key="rule_sub")
            if kw.strip() and not full.empty:
                n = full["description"].str.contains(kw.strip(), case=False, regex=False).sum()
                st.caption(f"Would apply to {n} existing transaction(s).")
            if st.button("Add rule", type="primary", disabled=not kw.strip()):
                db.set_rule("k:" + kw.strip().lower(), rc, rs)
                db.recategorize()
                st.rerun()
        with b:
            st.markdown("### Your rules")
            rules = {k: v for k, v in db.get_rules().items() if k[:2] in ("m:", "k:") or k.startswith("mi:")}
            if not rules:
                st.caption("No rules yet. Every category you fix in Transactions becomes a rule automatically.")
            else:
                kind = {"m:": "Payee is", "k:": "Contains", "mi:": "Payer is"}
                rt = pd.DataFrame([{"When": kind["mi:" if k.startswith("mi:") else k[:2]],
                                    "Text": k.split(":", 1)[1], "Category": v[0], "Label": v[1], "Delete": False, "key": k}
                                   for k, v in rules.items()]).sort_values(["When", "Text"])
                red = st.data_editor(rt.drop(columns="key"), hide_index=True, width="stretch", height=360, key="rules_ed",
                                     disabled=["When", "Text"],
                                     column_config={"Category": st.column_config.SelectboxColumn(options=cats, required=True),
                                                    "Delete": st.column_config.CheckboxColumn("🗑")})
                red["key"] = rt["key"].values
                if st.button("Save rules"):
                    for r in red.itertuples():
                        if r.Delete:
                            db.delete_rule(r.key)
                        else:
                            db.set_rule(r.key, r.Category, r.Label or "")
                    db.recategorize()
                    st.toast("Rules saved")
                    st.rerun()

    # ---------- display
    with t4:
        a, b = st.columns(2, gap="large")
        with a:
            sym2 = st.text_input("Currency symbol", db.get_setting("symbol", "₹"), max_chars=4)
            ind = st.toggle("Indian number format (1,00,000 · L · Cr)", value=db.get_setting("indian", "1") == "1")
            presets = ["All time", "This month", "Last month", "Last 3 months", "Last 6 months", "Last 12 months",
                       "This FY", "Last FY"]
            dp = st.selectbox("Default period when the app opens", presets,
                              index=presets.index(db.get_setting("default_period", "All time")))
        with b:
            st.markdown("**Flags I want to see**")
            fl_all = {"dup": "Duplicate charges", "fees": "Fees, forex & late charges", "subs": "Subscriptions",
                      "over": "Overspending vs my average", "budget": "Budget warnings", "tips": "Saving tips"}
            off = set(db.get_setting("flags_off", "").split(",")) - {""}
            on = {k: st.checkbox(v, value=k not in off, key=f"fl_{k}") for k, v in fl_all.items()}
        if st.button("Save display settings", type="primary"):
            db.set_setting("symbol", sym2 or "₹")
            db.set_setting("indian", "1" if ind else "0")
            db.set_setting("default_period", dp)
            db.set_setting("flags_off", ",".join(k for k, v in on.items() if not v))
            st.toast("Saved")
            st.rerun()

    st.divider()
    h = db.health()
    if h:
        st.caption(f"Health check · {h['statements']} statements · {h['transactions']:,} transactions · "
                   f"salary credits found: {h['salary_rows']} · investment txns: {h['invest_rows']} · "
                   f"uncategorised: {h['uncategorised']}")
