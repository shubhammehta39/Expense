"""LocalLedger — private money analyzer. Run:  streamlit run app.py"""
import pandas as pd
import streamlit as st

from ledger import db, ui, views

VERSION = "2.4"

st.set_page_config(page_title="LocalLedger", page_icon="🔒", layout="wide", initial_sidebar_state="expanded")
ui.inject_css()
ss = st.session_state

# ---------------------------------------------------------------- optional password lock
if db.has_password() and not ss.get("unlocked"):
    _, mid, _ = st.columns([1, 1, 1])
    with mid:
        st.markdown("# 🔒 LocalLedger")
        pw = st.text_input("Password", type="password")
        if st.button("Unlock", type="primary", width="stretch") or pw:
            if db.check_password(pw):
                ss.unlocked = True
                st.rerun()
            elif pw:
                st.error("Wrong password")
    st.stop()

# ---------------------------------------------------------------- navigation
P = {
    "overview": st.Page(views.overview, title="Overview", icon="🏠", default=True),
    "review": st.Page(views.month_review, title="Monthly review", icon="📅", url_path="review"),
    "spending": st.Page(views.spending, title="Spending", icon="📊", url_path="spending"),
    "alerts": st.Page(views.alerts, title="Alerts", icon="🚩", url_path="alerts"),
    "recurring": st.Page(views.recurring, title="Recurring", icon="🔁", url_path="recurring"),
    "cards": st.Page(views.cards, title="Credit cards", icon="💳", url_path="cards"),
    "charges": st.Page(views.charges, title="Charges & forex", icon="🧾", url_path="charges"),
    "income": st.Page(views.income, title="Income & savings", icon="💰", url_path="income"),
    "budget": st.Page(views.budget, title="Budget", icon="🎯", url_path="budget"),
    "ask": st.Page(views.ask, title="Ask", icon="💬", url_path="ask"),
    "calculator": st.Page(views.calculator, title="Calculator", icon="🧮", url_path="calculator"),
    "transactions": st.Page(views.transactions, title="Transactions", icon="📝", url_path="transactions"),
    "customise": st.Page(views.customise, title="Customise", icon="⚙️", url_path="customise"),
    "data": st.Page(views.data, title="Import & data", icon="📥", url_path="data"),
}
ss.pages = P
nav = st.navigation({"Analyse": [P[k] for k in ("overview", "review", "spending", "alerts", "recurring", "cards",
                                                 "charges", "income", "budget")],
                     "Tools": [P[k] for k in ("ask", "calculator", "transactions", "customise", "data")]},
                    expanded=True)

# ---------------------------------------------------------------- data + global filters
db.refresh_merchants()
db.apply_cat_types()
full = db.transactions()
sym = db.get_setting("symbol", "₹")
money = ui.make_money(sym, db.get_setting("indian", "1") == "1")
df, label, accounts = full, "All time", []

if not full.empty:
    with st.sidebar:
        st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)
        presets = ["All time", "This month", "Last month", "Last 3 months", "Last 6 months", "Last 12 months",
                   "This FY", "Last FY", "Custom"]
        dp = db.get_setting("default_period", "All time")
        label = st.selectbox("Period", presets, key="period", index=presets.index(dp) if dp in presets else 0)
        end = full["date"].max().normalize()
        mp = end.to_period("M")
        fy = end.year if end.month >= 4 else end.year - 1
        rng = {"All time": (full["date"].min(), end),
               "This month": (mp.start_time, end),
               "Last month": ((mp - 1).start_time, (mp - 1).end_time),
               "Last 3 months": ((mp - 2).start_time, end), "Last 6 months": ((mp - 5).start_time, end),
               "Last 12 months": ((mp - 11).start_time, end),
               "This FY": (pd.Timestamp(fy, 4, 1), end), "Last FY": (pd.Timestamp(fy - 1, 4, 1), pd.Timestamp(fy, 3, 31))}
        if label == "Custom":
            d = st.date_input("Dates", (full["date"].min().date(), end.date()))
            lo, hi = (pd.Timestamp(d[0]), pd.Timestamp(d[1])) if len(d) == 2 else (full["date"].min(), end)
        else:
            lo, hi = rng[label]
        all_acc = sorted(full["account"].unique())
        accounts = st.multiselect("Accounts", all_acc, default=all_acc, key="accs") or all_acc
        df = full[(full["date"] >= lo) & (full["date"] <= hi + pd.Timedelta(hours=23)) & full["account"].isin(accounts)]
        if label == "Custom":
            label = f"{lo:%d %b %Y} – {hi:%d %b %Y}"
        st.caption(f"🔒 Stored only on this computer · v{VERSION}")

ss.ctx = {"full": full, "df": df, "label": label, "accounts": accounts or sorted(full.get("account", pd.Series()).unique()),
          "money": money, "sym": sym}
if full.empty:
    st.sidebar.caption(f"LocalLedger v{VERSION}")
nav.run()
