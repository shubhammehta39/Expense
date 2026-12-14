"""Shared look & feel: CSS, KPI cards, flag cards, chart theme, number formatting."""
from __future__ import annotations

import html

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# Validated categorical palette (fixed order — colour follows the entity, never its rank)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
GREY = "#9aa3ad"
RECEIVED, SPENT = SERIES[0], SERIES[1]
TEXT, MUTED, GRID = "#191919", "#666666", "#ececec"

CSS = """
<style>
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] {visibility: hidden; height: 0;}
.block-container {padding-top: 1.6rem; padding-bottom: 2rem; max-width: 1400px;}
h1 {font-size: 1.55rem !important; font-weight: 650 !important; margin-bottom: .2rem !important;}
h3 {font-size: 1.02rem !important; font-weight: 600 !important; margin: .6rem 0 .3rem 0 !important;}
[data-testid="stSidebar"] {background: #fafafa;}
.kpis {display: grid; gap: 10px; margin: .4rem 0 1rem;}
@media (max-width: 1000px) {.kpis {grid-template-columns: repeat(2, 1fr) !important;}}
.kpi {background: #fff; border: 1px solid #ebebeb; border-radius: 12px; padding: 12px 14px;}
.kpi .l {font-size: .74rem; color: #666; text-transform: uppercase; letter-spacing: .03em;}
.kpi .v {font-size: 1.3rem; overflow: hidden; text-overflow: ellipsis; font-weight: 650; color: #191919; margin-top: 2px; white-space: nowrap;}
.kpi .s {font-size: .74rem; color: #666; margin-top: 1px;}
.flag {display: flex; gap: 10px; align-items: flex-start; padding: 9px 12px; border-radius: 10px;
       border: 1px solid #ececec; background: #fff; margin-bottom: 7px;}
.flag .ic {font-size: .95rem; line-height: 1.35rem;}
.flag .t {font-weight: 600; font-size: .9rem; color: #191919;}
.flag .d {font-size: .8rem; color: #666;}
.flag.alert {border-left: 4px solid #d93025;} .flag.watch {border-left: 4px solid #e8a400;}
.flag.tip {border-left: 4px solid #257de0;} .flag.good {border-left: 4px solid #188038;}
.sub {color: #666; font-size: .85rem; margin-top: -4px; margin-bottom: .6rem;}
.empty {padding: 40px; text-align: center; color: #666; border: 1px dashed #ddd; border-radius: 12px;}
</style>
"""
ICONS = {"alert": "⛔", "watch": "⚠️", "tip": "💡", "good": "✅"}
LABELS = {"alert": "Alert", "watch": "Watch", "tip": "Tip", "good": "Good"}


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- numbers
def _indian(n: float) -> str:
    s = f"{abs(n):.0f}"
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return s


def make_money(symbol: str, indian: bool):
    def money(v, short=False):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return "—"
        sign = "-" if v < 0 else ""
        a = abs(v)
        if short and indian:
            if a >= 1e7:
                return f"{sign}{symbol}{a / 1e7:.2f} Cr"
            if a >= 1e5:
                return f"{sign}{symbol}{a / 1e5:.2f} L"
        if short and not indian and a >= 1e6:
            return f"{sign}{symbol}{a / 1e6:.2f}M"
        body = _indian(a) if indian else f"{a:,.0f}"
        return f"{sign}{symbol}{body}"
    return money


def pct(v):
    return "—" if v is None or pd.isna(v) else f"{v:.0%}"


# ---------------------------------------------------------------- components
def header(title: str, sub: str | None = None):
    st.markdown(f"# {title}")
    if sub:
        st.markdown(f"<div class='sub'>{html.escape(sub)}</div>", unsafe_allow_html=True)


def kpis(items: list[tuple]):
    """items: (label, value, subtext)"""
    cells = "".join(f"<div class='kpi'><div class='l'>{html.escape(l)}</div><div class='v'>{html.escape(str(v))}</div>"
                    f"<div class='s'>{html.escape(s or '')}</div></div>" for l, v, s in items)
    st.markdown(f"<div class='kpis' style='grid-template-columns: repeat({len(items)}, minmax(0, 1fr))'>{cells}</div>",
                unsafe_allow_html=True)


def flags(items: list[dict], limit=None):
    if not items:
        st.markdown("<div class='flag good'><div class='ic'>✅</div><div><div class='t'>Nothing to flag</div>"
                    "<div class='d'>No unusual charges, fees or overspending found.</div></div></div>",
                    unsafe_allow_html=True)
        return
    for f in items[:limit]:
        st.markdown(f"<div class='flag {f['level']}'><div class='ic' title='{LABELS[f['level']]}'>{ICONS[f['level']]}"
                    f"</div><div><div class='t'>{html.escape(f['title'])}</div><div class='d'>{html.escape(f['detail'])}"
                    f"</div></div></div>", unsafe_allow_html=True)


def empty(msg: str):
    st.markdown(f"<div class='empty'>{html.escape(msg)}</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------- charts
def style(fig: go.Figure, height=320, legend=True, symbol=""):
    fig.update_layout(
        height=height, margin=dict(l=4, r=4, t=8, b=4), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, -apple-system, Segoe UI, sans-serif", size=12, color=TEXT),
        showlegend=legend, legend=dict(orientation="h", y=1.08, x=0, title=None, font=dict(color=MUTED)),
        hoverlabel=dict(bgcolor="white", font_size=12, bordercolor="#ddd"), bargap=0.35, bargroupgap=0.08)
    fig.update_xaxes(showgrid=False, linecolor="#d0d0d0", tickfont=dict(color=MUTED), title=None)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED), title=None,
                     tickprefix=symbol, separatethousands=True)
    return fig


def color_map(names) -> dict:
    """Stable colour per name: top-7 get series colours in fixed order, 'Everything else' is grey."""
    m, i = {}, 0
    for n in names:
        if n in ("Everything else", "Other"):
            m[n] = GREY
        elif i < len(SERIES):
            m[n] = SERIES[i]
            i += 1
        else:
            m[n] = GREY
    return m


def hbar(labels, values, symbol="", color=SERIES[0], height=None, text=None, money=None):
    labels, values = list(labels)[::-1], list(values)[::-1]
    fig = go.Figure(go.Bar(x=values, y=labels, orientation="h", marker=dict(color=color, cornerradius=4),
                           text=[money(v) for v in values] if money else None, textposition="outside",
                           cliponaxis=False, hovertemplate="%{y}: " + symbol + "%{x:,.0f}<extra></extra>"))
    style(fig, height or max(180, 30 * len(labels) + 30), legend=False, symbol=symbol)
    fig.update_xaxes(showticklabels=False, showgrid=False, range=[0, (max(values) if values else 1) * 1.22])
    fig.update_yaxes(tickprefix="", gridcolor="rgba(0,0,0,0)")
    return fig


def table(df: pd.DataFrame, money_cols=(), pct_cols=(), date_cols=(), symbol="", height=None, **kw):
    cfg = {c: st.column_config.NumberColumn(format=f"{symbol}%,.0f") for c in money_cols if c in df}
    cfg |= {c: st.column_config.NumberColumn(format="percent") for c in pct_cols if c in df}
    cfg |= {c: st.column_config.DateColumn(format="DD MMM YYYY") for c in date_cols if c in df}
    nice = {"merchant": "Payee", "spend": "Amount", "amount": "Amount", "sub": "Type", "mode": "Via",
            "account": "Account", "date": "Date", "category": "Category", "description": "Full description",
            "currency": "Currency", "fx_amount": "Foreign amt"}
    for col, lab in nice.items():
        if col in df and col not in cfg:
            cfg[col] = st.column_config.Column(lab)
        elif col in df and col in cfg:
            cfg[col]["label"] = lab
    cfg |= kw.pop("column_config", {})
    st.dataframe(df, hide_index=True, width="stretch", column_config=cfg, height=height or "auto", **kw)
