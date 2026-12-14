"""Turns PDF / CSV / Excel bank and credit-card statements into one clean table.

Output columns: date, description, amount (credit +, debit -), balance, source
Everything happens in memory on your machine.
"""
from __future__ import annotations

import csv
import io
import re

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------
# Column-name aliases used by different banks
# --------------------------------------------------------------------------
ALIASES = {
    "date": ["txn date", "transaction date", "tran date", "trans date", "date", "posting date",
             "post date", "txn dt", "value date", "value dt"],
    "description": ["description", "narration", "particulars", "transaction details", "details",
                    "remarks", "transaction remarks", "transaction description", "merchant", "payee"],
    "drcr": ["dr/cr", "cr/dr", "dr / cr", "debit/credit", "txn type", "transaction type", "type"],
    "debit": ["debit", "withdrawal", "withdrawals", "withdrawal amt", "withdrawal amount", "debit amount",
              "dr amount", "dr", "paid out", "money out", "debits"],
    "credit": ["credit", "deposit", "deposits", "deposit amt", "deposit amount", "credit amount",
               "cr amount", "cr", "paid in", "money in", "credits"],
    "amount": ["amount", "transaction amount", "txn amount", "amt", "billing amount"],
    "balance": ["balance", "closing balance", "running balance", "available balance", "bal", "book balance"],
}
FIELDS = list(ALIASES)

DATE_PAT = (r"(?:\d{4}-\d{2}-\d{2}"
            r"|\d{1,2}[/\-. ](?:\d{1,2}|[A-Za-z]{3,9})[/\-. ,]{1,2}\d{2,4}"
            r"|[A-Za-z]{3,9} \d{1,2},? \d{4})")
DATE_RE = re.compile(DATE_PAT)
AMT_RE = re.compile(r"(?<![\w.,])\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}\)?(?:\s?(?:Cr|Dr|CR|DR|cr|dr)\b)?")
STOP_LINES = re.compile(r"opening balance|closing balance|page \d|statement summary|total|generated on|"
                        r"this is a computer|end of statement|brought forward|carried forward", re.I)
CREDIT_HINTS = re.compile(r"salary|refund|reversal|cashback|interest|\bcr\b|by transfer|neft cr|imps cr|"
                          r"deposit|received|payment received|thank you", re.I)


class StatementError(Exception):
    pass


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _norm(s) -> str:
    s = str(s or "").lower().replace("\n", " ")
    s = re.sub(r"\(.*?\)", " ", s)          # drop things like "(INR)"
    s = re.sub(r"[^a-z/ ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _match_columns(headers) -> dict:
    normed = [_norm(h) for h in headers]
    found, used = {}, set()
    for field in FIELDS:
        for exact in (True, False):
            for alias in ALIASES[field]:
                if not exact and len(alias) < 4:
                    continue
                for i, h in enumerate(normed):
                    if i in used or not h:
                        continue
                    if (h == alias) if exact else (alias in h):
                        found[field] = i
                        used.add(i)
                        break
                if field in found:
                    break
            if field in found:
                break
    return found


def _is_header(m: dict) -> bool:
    return "date" in m and "description" in m and any(k in m for k in ("debit", "credit", "amount"))


def _to_num(s):
    """'1,23,456.78 Cr' -> 123456.78 ; '(500.00)' -> -500 ; '' -> nan"""
    if s is None:
        return np.nan
    if isinstance(s, (int, float, np.number)):
        return float(s)
    t = str(s).strip()
    if not t or t in {"-", "--", "nan", "None"}:
        return np.nan
    neg = t.startswith("(") and t.endswith(")")
    t = re.sub(r"(?i)\b(cr|dr)\b\.?", "", t)
    t = re.sub(r"[^\d.\-]", "", t)
    if t in {"", "-", ".", "-."}:
        return np.nan
    try:
        v = float(t)
    except ValueError:
        return np.nan
    return -abs(v) if neg else v


def _suffix(s) -> str:
    m = re.search(r"(?i)\b(cr|dr)\b\.?\s*$", str(s or "").strip())
    return m.group(1).lower() if m else ""


def _parse_date(s, dayfirst=True):
    if isinstance(s, pd.Timestamp):
        return s
    m = DATE_RE.search(str(s or ""))
    if not m:
        return pd.NaT
    txt = m.group(0)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
        return pd.to_datetime(txt, format="%Y-%m-%d", errors="coerce")
    try:
        return pd.to_datetime(txt, dayfirst=dayfirst, errors="coerce")
    except Exception:
        return pd.NaT


# --------------------------------------------------------------------------
# Grid (list of rows) -> standard table
# --------------------------------------------------------------------------
def _grid_to_records(rows: list[list]) -> list[dict]:
    hidx, m = None, None
    for i, row in enumerate(rows):
        mm = _match_columns(row)
        if _is_header(mm):
            hidx, m = i, mm
            break
    if m is None:
        return []
    recs = []
    for row in rows[hidx + 1:]:
        row = ["" if c is None else str(c).strip() for c in row]
        if not any(row):
            continue
        if _is_header(_match_columns(row)):      # header repeated on next page
            continue
        recs.append({f: (row[m[f]] if f in m and m[f] < len(row) else "") for f in FIELDS})
    return recs


def _records_to_df(recs: list[dict], dayfirst=True) -> pd.DataFrame:
    out = []
    for r in recs:
        d = _parse_date(r.get("date"), dayfirst)
        desc = re.sub(r"\s+", " ", str(r.get("description") or "")).strip()
        deb, cred, amt = _to_num(r.get("debit")), _to_num(r.get("credit")), _to_num(r.get("amount"))
        no_money = all(pd.isna(x) for x in (deb, cred, amt))
        if pd.isna(d):
            # continuation line of the previous transaction's narration
            if out and desc and no_money:
                out[-1]["description"] = (out[-1]["description"] + " " + desc).strip()
            continue
        out.append({
            "date": d, "description": desc, "debit": deb, "credit": cred, "amount_raw": amt,
            "suffix": _suffix(r.get("amount")) or _suffix(r.get("debit")) or _suffix(r.get("credit")),
            "drcr": str(r.get("drcr") or "").lower(), "balance": _to_num(r.get("balance")),
        })
    if not out:
        return pd.DataFrame()
    df = pd.DataFrame(out)
    return _resolve_signs(df)


def _resolve_signs(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    has_dc = df["debit"].notna() | df["credit"].notna()
    df["amount"] = np.where(has_dc, df["credit"].fillna(0) - df["debit"].abs().fillna(0), np.nan)
    df["sign_known"] = has_dc

    amt_rows = ~has_dc & df["amount_raw"].notna()
    if amt_rows.any():
        sub = df[amt_rows]
        any_cr, any_dr = (sub["suffix"] == "cr").any(), (sub["suffix"] == "dr").any()
        for i, r in sub.iterrows():
            a = abs(r["amount_raw"])
            flag = r["suffix"] or ("dr" if re.search(r"\bd|debit", r["drcr"]) else
                                   "cr" if re.search(r"\bc|credit", r["drcr"]) else "")
            if flag == "dr":
                df.at[i, "amount"], df.at[i, "sign_known"] = -a, True
            elif flag == "cr":
                df.at[i, "amount"], df.at[i, "sign_known"] = a, True
            elif r["amount_raw"] < 0:
                df.at[i, "amount"], df.at[i, "sign_known"] = r["amount_raw"], True
            elif any_cr and not any_dr:      # credit-card style: plain = charge
                df.at[i, "amount"], df.at[i, "sign_known"] = -a, True
            elif any_dr and not any_cr:
                df.at[i, "amount"], df.at[i, "sign_known"] = a, True
            else:
                df.at[i, "amount"] = a
    df = _infer_from_balance(df)
    # still unknown -> use narration hints
    unk = ~df["sign_known"] & df["amount"].notna()
    for i in df[unk].index:
        a = abs(df.at[i, "amount"])
        df.at[i, "amount"] = a if CREDIT_HINTS.search(df.at[i, "description"]) else -a
    df = df[df["amount"].notna() & (df["amount"] != 0)]
    return df[["date", "description", "amount", "balance"]].reset_index(drop=True)


def _infer_from_balance(df: pd.DataFrame) -> pd.DataFrame:
    if df["balance"].notna().sum() < 3 or df["sign_known"].all():
        return df
    descending = df["date"].iloc[0] > df["date"].iloc[-1]
    bal = df["balance"]
    delta = (bal - bal.shift(-1)) if descending else (bal - bal.shift(1))
    tol = 0.02 + 0.001 * df["amount"].abs()
    ok = ~df["sign_known"] & delta.notna() & ((delta.abs() - df["amount"].abs()).abs() <= tol)
    df.loc[ok, "amount"] = np.sign(delta[ok]) * df.loc[ok, "amount"].abs()
    df.loc[ok, "sign_known"] = True
    return df


# --------------------------------------------------------------------------
# File readers
# --------------------------------------------------------------------------
def _read_csv_grid(data: bytes) -> list[list]:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    return [row for row in csv.reader(io.StringIO(text), delimiter=delim)]


def _read_excel_grids(data: bytes) -> list[list[list]]:
    grids = []
    try:
        sheets = pd.read_excel(io.BytesIO(data), header=None, dtype=object, sheet_name=None)
        grids = [df.where(df.notna(), "").values.tolist() for df in sheets.values()]
    except Exception:
        # many Indian banks export ".xls" that is really an HTML page
        try:
            tables = pd.read_html(io.BytesIO(data), header=None)
            grids = [t.where(t.notna(), "").values.tolist() for t in tables]
        except Exception as e:
            raise StatementError(f"Could not read the Excel file: {e}")
    return grids


def _pdf_text_records(text: str) -> list[dict]:
    line_re = re.compile(r"^\s*(" + DATE_PAT + r")\s+(.*)$")
    recs, cur = [], None
    for line in text.splitlines():
        if not line.strip():
            continue
        m = line_re.match(line)
        if m:
            rest = re.sub(r"^\s*" + DATE_PAT + r"\s+", "", m.group(2))  # drop value-date column
            amts = list(AMT_RE.finditer(rest))
            desc = rest[:amts[0].start()].strip() if amts else rest.strip()
            cur = {"date": m.group(1), "description": desc, "amounts": [a.group(0) for a in amts]}
            recs.append(cur)
        elif cur is not None:
            if STOP_LINES.search(line):
                cur = None
                continue
            amts = list(AMT_RE.finditer(line))
            if not cur["amounts"] and amts:
                cur["description"] += " " + line[:amts[0].start()].strip()
                cur["amounts"] = [a.group(0) for a in amts]
            elif not amts and len(line) < 120:
                cur["description"] += " " + line.strip()
    out = []
    for r in recs:
        a = r["amounts"]
        if not a:
            continue
        out.append({"date": r["date"], "description": r["description"],
                    "amount": a[-2] if len(a) >= 2 else a[-1],
                    "balance": a[-1] if len(a) >= 2 else "",
                    "debit": "", "credit": "", "drcr": ""})
    return out


def _read_pdf(data: bytes, password: str | None, dayfirst: bool) -> pd.DataFrame:
    import pdfplumber
    try:
        pdf = pdfplumber.open(io.BytesIO(data), password=password or None)
    except Exception as e:
        msg = (repr(e) + repr(e.__context__)).lower()
        if "password" in msg or "encrypt" in msg or "pdfpassword" in type(e).__name__.lower():
            raise StatementError(("Wrong PDF password." if password else "This PDF is password-protected.") +
                                 " Enter the password in the sidebar "
                                 "(Indian banks often use something like your DOB or customer ID).")
        raise StatementError(f"Could not open PDF: {e}")
    rows, text_parts = [], []
    with pdf:
        for page in pdf.pages:
            for t in page.extract_tables() or []:
                rows.extend(t)
            text_parts.append(page.extract_text() or "")
    text = "\n".join(text_parts)
    if not text.strip():
        raise StatementError("This PDF has no readable text (it is probably a scanned image). "
                             "Download the statement as CSV/Excel or a text PDF from net banking instead.")
    a = _records_to_df(_grid_to_records(rows), dayfirst)
    b = _records_to_df(_pdf_text_records(text), dayfirst)
    return (a if len(a) >= len(b) else b), text


BANKS = {
    "HDFC Bank": ["hdfc bank"], "SBI": ["state bank of india", "sbi card", "onlinesbi"],
    "ICICI Bank": ["icici bank"], "Axis Bank": ["axis bank"], "Kotak": ["kotak mahindra", "kotak"],
    "IDFC FIRST": ["idfc first"], "Yes Bank": ["yes bank"], "IndusInd": ["indusind"],
    "AU Bank": ["au small finance"], "Federal Bank": ["federal bank"], "Bank of Baroda": ["bank of baroda"],
    "PNB": ["punjab national bank"], "Canara Bank": ["canara bank"], "Union Bank": ["union bank of india"],
    "RBL Bank": ["rbl bank"], "AmEx": ["american express"], "HSBC": ["hsbc"],
    "Standard Chartered": ["standard chartered"], "Citi": ["citibank"], "OneCard": ["onecard"],
    "DTB": ["diamond trust"], "CRDB": ["crdb"], "NMB": ["nmb bank"], "Equity Bank": ["equity bank"],
    "KCB": ["kcb bank"], "Stanbic": ["stanbic"], "NBC": ["nbc bank"], "Absa": ["absa"],
    "Co-op Bank": ["co-operative bank of kenya"], "Exim": ["exim bank"], "Jupiter": ["jupiter"], "Fi": ["fi money"],
}
_CARD_RX = re.compile(r"total amount due|minimum amount due|total dues|min\.? amt due|credit limit|"
                      r"available credit|credit card statement|card statement|statement of card|payment due date",
                      re.I)
_NAME_HINTS = {"hdfc": "HDFC Bank", "sbi": "SBI", "icici": "ICICI Bank", "axis": "Axis Bank", "kotak": "Kotak",
               "idfc": "IDFC FIRST", "amex": "AmEx", "hsbc": "HSBC", "crdb": "CRDB", "nmb": "NMB", "dtb": "DTB",
               "equity": "Equity Bank", "stanbic": "Stanbic", "yes": "Yes Bank", "indusind": "IndusInd",
               "rbl": "RBL Bank", "onecard": "OneCard", "federal": "Federal Bank"}


def detect_meta(name: str, text: str, df: pd.DataFrame) -> dict:
    # only look at the header/footer of the statement, not the narrations
    low = (text[:2500] + "\n" + text[-1500:]).lower()
    scores = {b: sum(low.count(k) for k in keys) for b, keys in BANKS.items()}
    bank = max(scores, key=scores.get) if max(scores.values(), default=0) > 0 else ""
    if not bank:
        for tok in re.split(r"[^a-z]+", name.lower()):
            if tok in _NAME_HINTS:
                bank = _NAME_HINTS[tok]
                break
    m = re.search(r"[xX*]{2,}[\s-]?(\d{4})", name) or re.search(r"[xX*]{2,}[\s-]?(\d{4})\b", text)
    last4 = m.group(1) if m else ""
    has_running_balance = df["balance"].notna().mean() > 0.8
    is_card = (bool(_CARD_RX.search(low)) or bool(re.search(r"(?i)credit.?card|\bcc\b|card", name))) \
        and not has_running_balance
    kind = "Credit card" if is_card else "Bank account"
    label = f"{bank or 'Account'} {'Card' if is_card else 'A/c'}" + (f" ••{last4}" if last4 else "")
    return {"bank": bank or "Unknown", "last4": last4, "kind": kind, "account": label,
            "start": df["date"].min(), "end": df["date"].max(), "n": len(df)}


def parse_statement(name: str, data: bytes, password: str | None = None, dayfirst: bool = True):
    """Returns (transactions DataFrame, metadata dict)."""
    ext = name.lower().rsplit(".", 1)[-1]
    text = ""
    if ext == "pdf":
        df, text = _read_pdf(data, (password or "").strip(), dayfirst)
    elif ext in ("csv", "txt", "tsv"):
        grid = _read_csv_grid(data)
        text = "\n".join(" ".join(map(str, r)) for r in grid[:60])
        df = _records_to_df(_grid_to_records(grid), dayfirst)
    elif ext in ("xlsx", "xls", "xlsm"):
        df = pd.DataFrame()
        for grid in _read_excel_grids(data):
            d = _records_to_df(_grid_to_records(grid), dayfirst)
            if len(d) > len(df):
                df = d
                text = "\n".join(" ".join(map(str, r)) for r in grid[:60])
    else:
        raise StatementError(f"Unsupported file type: .{ext}")
    if df.empty:
        raise StatementError("Couldn't find a transaction table in this file. Check it has columns like "
                             "Date, Narration/Description and Debit/Credit or Amount.")
    df = df.sort_values("date", kind="stable").reset_index(drop=True)
    return df, detect_meta(name, text, df)


def combine(frames: list[pd.DataFrame]) -> pd.DataFrame:
    df = pd.concat(frames, ignore_index=True)
    # drop rows that appear in two overlapping statements (same balance = same txn)
    has_bal = df["balance"].notna()
    dedup = df[has_bal].drop_duplicates(subset=["date", "description", "amount", "balance"])
    df = pd.concat([dedup, df[~has_bal]]).sort_values("date", kind="stable").reset_index(drop=True)
    df["id"] = range(len(df))
    return df
