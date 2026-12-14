"""Calculator maths: safe expression evaluator + personal-finance formulas."""
from __future__ import annotations

import ast
import math
import operator as op

import pandas as pd

_OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Pow: op.pow,
        ast.Mod: op.mod, ast.FloorDiv: op.floordiv, ast.USub: op.neg, ast.UAdd: op.pos}
_FUNCS = {"sqrt": math.sqrt, "round": round, "abs": abs, "min": min, "max": max, "log": math.log10, "ln": math.log}


def safe_eval(expr: str) -> float:
    """Evaluates arithmetic like '12,500 * 12 + 18%' safely (no code execution)."""
    e = expr.replace(",", "").replace("×", "*").replace("÷", "/").replace("^", "**").strip()
    # "x + 18%"  -> x * 1.18 ;  "x - 10%" -> x * 0.9 ; "18% of 5000" -> 0.18*5000
    import re
    e = re.sub(r"([\d.]+)\s*%\s*of\s*", r"(\1/100)*", e)
    e = re.sub(r"(.+?)\s*([+-])\s*([\d.]+)\s*%$", r"(\1)*(1\2\3/100)", e)
    e = re.sub(r"([\d.]+)\s*%", r"(\1/100)", e)
    e = re.sub(r"(\d+(?:\.\d+)?)\s*[kK]\b", r"(\1*1000)", e)
    e = re.sub(r"(\d+(?:\.\d+)?)\s*[lL]\b", r"(\1*100000)", e)
    e = re.sub(r"(\d+(?:\.\d+)?)\s*(?:cr|Cr|CR)\b", r"(\1*10000000)", e)

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS:
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError("Only numbers and + − × ÷ ^ % ( ) are allowed")
    return ev(ast.parse(e, mode="eval"))


def emi(principal, annual_rate, months):
    r = annual_rate / 1200
    if r == 0:
        return principal / months
    return principal * r * (1 + r) ** months / ((1 + r) ** months - 1)


def amortization(principal, annual_rate, months) -> pd.DataFrame:
    e, r, bal, rows = emi(principal, annual_rate, months), annual_rate / 1200, principal, []
    for m in range(1, months + 1):
        intr = bal * r
        prin = e - intr
        bal = max(bal - prin, 0)
        rows.append({"Month": m, "Interest": intr, "Principal": prin, "Balance": bal})
    return pd.DataFrame(rows)


def sip_fv(monthly, annual_rate, years, step_up=0.0):
    r, total, invested, amt, rows = annual_rate / 1200, 0.0, 0.0, monthly, []
    for y in range(1, int(years) + 1):
        for _ in range(12):
            total = (total + amt) * (1 + r)
            invested += amt
        rows.append({"Year": y, "Invested": invested, "Value": total})
        amt *= 1 + step_up / 100
    return total, invested, pd.DataFrame(rows)


def sip_needed(goal, annual_rate, years):
    r, n = annual_rate / 1200, int(years * 12)
    if r == 0:
        return goal / n
    return goal / ((((1 + r) ** n - 1) / r) * (1 + r))


def lumpsum_fv(amount, annual_rate, years, comp_per_year=4):
    return amount * (1 + annual_rate / 100 / comp_per_year) ** (comp_per_year * years)


def forex_cost(foreign_amount, rate, markup_pct=3.5, gst_pct=18.0):
    base = foreign_amount * rate
    markup = base * markup_pct / 100
    gst = markup * gst_pct / 100
    return {"base": base, "markup": markup, "gst": gst, "total": base + markup + gst}
