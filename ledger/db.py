"""Local SQLite storage — the only place your data lives (data/ledger.db)."""
from __future__ import annotations

import hashlib
import re
import os
import secrets
import sqlite3
import tempfile
from pathlib import Path

import pandas as pd

from . import categorizer as C

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "ledger.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS statements (
    id INTEGER PRIMARY KEY, file_hash TEXT UNIQUE, file_name TEXT, bank TEXT, account TEXT, kind TEXT,
    period_start TEXT, period_end TEXT, n_txn INTEGER, imported_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY, statement_id INTEGER REFERENCES statements(id) ON DELETE CASCADE,
    date TEXT, description TEXT, amount REAL, balance REAL, merchant TEXT, category TEXT, sub TEXT,
    currency TEXT, fx_amount REAL, manual INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_tx_date ON transactions(date);
CREATE TABLE IF NOT EXISTS rules (pattern TEXT PRIMARY KEY, category TEXT, sub TEXT);
CREATE TABLE IF NOT EXISTS custom_categories (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS budgets (category TEXT PRIMARY KEY, amount REAL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(transactions)")}
    if "note" not in cols:
        con.execute("ALTER TABLE transactions ADD COLUMN note TEXT DEFAULT ''")
    return con


# ---------------------------------------------------------------- settings
def get_setting(key, default=None):
    with connect() as con:
        r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_setting(key, value):
    with connect() as con:
        if value is None:
            con.execute("DELETE FROM settings WHERE key=?", (key,))
        else:
            con.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))


def _hash_pw(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()


def set_password(pw: str | None):
    if not pw:
        set_setting("pw", None)
        return
    salt = secrets.token_hex(16)
    set_setting("pw", f"{salt}${_hash_pw(pw, salt)}")


def check_password(pw: str) -> bool:
    stored = get_setting("pw")
    if not stored:
        return True
    salt, h = stored.split("$", 1)
    return secrets.compare_digest(_hash_pw(pw, salt), h)


def has_password() -> bool:
    return bool(get_setting("pw"))


# ---------------------------------------------------------------- rules & categories
DEFAULT_SALARY = "TDF, TDFS3, Digital Fifth, The Digital Fifth"
DEFAULT_INVEST = "Angel One, AngelOne, Angel Broking, Motilal, Motilal Oswal"


def get_rules() -> dict:
    with connect() as con:
        r = {p: (c, s or "") for p, c, s in con.execute("SELECT pattern, category, sub FROM rules")}
    r["_salary"] = C.keyword_regex(get_setting("salary_kw", DEFAULT_SALARY))
    r["_invest"] = C.keyword_regex(get_setting("invest_kw", DEFAULT_INVEST))
    names = [n.strip() for n in (get_setting("self_names", "") or "").split(",") if len(n.strip()) >= 5]
    r["_self"] = re.compile("|".join(r"\s*".join(map(re.escape, n.lower().split())) for n in names)) if names else None
    return r


def set_rule(pattern: str, category: str, sub: str = ""):
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO rules VALUES (?,?,?)", (pattern.lower(), category, sub))


def delete_rule(pattern: str):
    with connect() as con:
        con.execute("DELETE FROM rules WHERE pattern=?", (pattern,))


def all_categories() -> list[str]:
    with connect() as con:
        custom = [r[0] for r in con.execute("SELECT name FROM custom_categories ORDER BY name")]
    return C.CATEGORIES + [c for c in custom if c not in C.CATEGORIES]


def add_category(name: str):
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO custom_categories VALUES (?)", (name.strip(),))


# ---------------------------------------------------------------- statements
def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_statement(fhash: str):
    with connect() as con:
        r = con.execute("SELECT id, file_name, imported_at FROM statements WHERE file_hash=?", (fhash,)).fetchone()
    return r


def add_statement(meta: dict, df: pd.DataFrame, fhash: str, file_name: str) -> tuple[int, int]:
    """Saves a statement. Skips transactions already stored from an overlapping statement of the same
    account. Returns (inserted, skipped)."""
    with connect() as con:
        existing = pd.read_sql_query(
            "SELECT t.date, t.description, t.amount, t.balance FROM transactions t "
            "JOIN statements s ON s.id=t.statement_id WHERE s.account=?", con, params=(meta["account"],))
        keys = set(zip(existing["date"], existing["description"], existing["amount"].round(2),
                       existing["balance"].round(2).fillna(-1e18)))
        cur = con.execute(
            "INSERT INTO statements (file_hash, file_name, bank, account, kind, period_start, period_end, n_txn)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (fhash, file_name, meta["bank"], meta["account"], meta["kind"], str(meta["start"].date()),
             str(meta["end"].date()), len(df)))
        sid = cur.lastrowid
        rows, skipped = [], 0
        for r in df.itertuples():
            k = (str(r.date.date()), r.description, round(r.amount, 2),
                 round(r.balance, 2) if pd.notna(r.balance) else -1e18)
            if k in keys and pd.notna(r.balance):
                skipped += 1
                continue
            rows.append((sid, str(r.date.date()), r.description, float(r.amount),
                         None if pd.isna(r.balance) else float(r.balance), r.merchant, r.category, r.sub,
                         r.currency, None if pd.isna(r.fx_amount) else float(r.fx_amount),
                         int(getattr(r, "manual", 0) or 0)))
        con.executemany("INSERT INTO transactions (statement_id, date, description, amount, balance, merchant,"
                        " category, sub, currency, fx_amount, manual) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        con.execute("UPDATE statements SET n_txn=? WHERE id=?", (len(rows), sid))
    return len(rows), skipped


def statements() -> pd.DataFrame:
    with connect() as con:
        return pd.read_sql_query("SELECT id, account, kind, bank, file_name, period_start, period_end, n_txn, "
                                 "imported_at FROM statements ORDER BY period_end DESC", con)


def delete_statement(sid: int):
    with connect() as con:
        con.execute("DELETE FROM transactions WHERE statement_id=?", (sid,))
        con.execute("DELETE FROM statements WHERE id=?", (sid,))


def delete_all():
    with connect() as con:
        for t in ("transactions", "statements", "rules", "custom_categories", "budgets"):
            con.execute(f"DELETE FROM {t}")


# ---------------------------------------------------------------- transactions
def transactions() -> pd.DataFrame:
    with connect() as con:
        df = pd.read_sql_query(
            "SELECT t.*, s.account, s.kind, s.bank FROM transactions t JOIN statements s ON s.id=t.statement_id",
            con)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    df["sub"] = df["sub"].fillna("")
    df["currency"] = df["currency"].fillna("")
    df["mode"] = df["description"].map(C.mode_of)
    df["note"] = df["note"].fillna("") if "note" in df else ""
    # legacy rows from older versions
    df.loc[(df["category"] == "Transfers") & (df["sub"] == "Self"), ["category", "sub"]] = ["Self Transfer", ""]
    return df.sort_values(["date", "id"]).reset_index(drop=True)


def save_notes(edits: pd.DataFrame):
    with connect() as con:
        con.executemany("UPDATE transactions SET note=? WHERE id=?",
                        [(str(n or ""), int(i)) for i, n in zip(edits["id"], edits["note"])])


def save_edits(edits: pd.DataFrame, remember=True):
    """edits: columns id, category, sub, merchant. Marks rows as manual and (optionally) remembers the
    merchant → category mapping, then re-applies rules to all non-manual rows."""
    with connect() as con:
        for r in edits.itertuples():
            con.execute("UPDATE transactions SET category=?, sub=?, merchant=?, manual=1 WHERE id=?",
                        (r.category, r.sub or "", r.merchant, int(r.id)))
            if remember:
                con.execute("INSERT OR REPLACE INTO rules VALUES (?,?,?)",
                            ("m:" + str(r.merchant).lower(), r.category, r.sub or ""))
    recategorize()


def update_amounts(edits: pd.DataFrame):
    with connect() as con:
        for r in edits.itertuples():
            con.execute("UPDATE transactions SET date=?, description=?, amount=? WHERE id=?",
                        (str(pd.Timestamp(r.date).date()), r.description, float(r.amount), int(r.id)))


MERCHANT_VERSION = "6"


def refresh_merchants():
    """Re-derive payee names for non-edited rows when the naming logic improves (runs once per upgrade)."""
    if get_setting("merchant_v") == MERCHANT_VERSION:
        return
    with connect() as con:
        rows = con.execute("SELECT id, description FROM transactions WHERE manual=0").fetchall()
        con.executemany("UPDATE transactions SET merchant=? WHERE id=?", [(C.merchant_of(d), i) for i, d in rows])
    set_setting("merchant_v", MERCHANT_VERSION)
    recategorize()


def recategorize():
    rules = get_rules()
    with connect() as con:
        df = pd.read_sql_query("SELECT id, description, amount, merchant FROM transactions WHERE manual=0", con)
        if df.empty:
            return
        res = [C.categorize_one(d, a, m, rules) for d, a, m in zip(df["description"], df["amount"], df["merchant"])]
        con.executemany("UPDATE transactions SET category=?, sub=? WHERE id=?",
                        [(c, s, int(i)) for (c, s), i in zip(res, df["id"])])


# ---------------------------------------------------------------- budgets
def budgets() -> dict:
    with connect() as con:
        return dict(con.execute("SELECT category, amount FROM budgets").fetchall())


def set_budgets(b: dict):
    with connect() as con:
        con.execute("DELETE FROM budgets")
        con.executemany("INSERT INTO budgets VALUES (?,?)", [(k, float(v)) for k, v in b.items() if v and v > 0])


# ---------------------------------------------------------------- backup / restore
def backup_bytes() -> bytes:
    connect().close()
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(tmp)
    with dst:
        src.backup(dst)
    src.close(), dst.close()
    data = Path(tmp).read_bytes()
    os.remove(tmp)
    return data


def restore(data: bytes):
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.write(fd, data)
    os.close(fd)
    try:
        con = sqlite3.connect(tmp)
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        con.close()
        if not {"statements", "transactions"} <= names:
            raise ValueError("This file isn't a LocalLedger backup.")
        src, dst = sqlite3.connect(tmp), sqlite3.connect(DB_PATH)
        with dst:
            src.backup(dst)
        src.close(), dst.close()
    finally:
        os.remove(tmp)


# ---------------------------------------------------------------- category customisation
import json

TYPES = ["Need", "Want", "Not spending"]


def default_type(cat: str) -> str:
    if cat in C.NEUTRAL:
        return "Not spending"
    return "Need" if cat in C.NEEDS else "Want"


def get_cat_types() -> dict:
    try:
        saved = json.loads(get_setting("cat_types", "{}"))
    except Exception:
        saved = {}
    return {c: saved.get(c, default_type(c)) for c in all_categories() if c not in ("Income", "Transfers")}


def set_cat_types(d: dict):
    set_setting("cat_types", json.dumps(d))
    apply_cat_types()


_BASE_NEUTRAL = set(C.NEUTRAL)
_BASE_NEEDS = set(C.NEEDS)
_BASE_DISC = set(C.DISCRETIONARY)


def apply_cat_types():
    """Pushes your Need / Want / Not-spending choices into the analysis (sets are shared, so edit in place)."""
    t = get_cat_types()
    C.NEUTRAL.clear()
    C.NEUTRAL.update({c for c, v in t.items() if v == "Not spending"})
    C.NEEDS.clear()
    C.NEEDS.update({c for c, v in t.items() if v == "Need"})
    C.DISCRETIONARY.clear()
    C.DISCRETIONARY.update({c for c in _BASE_DISC if t.get(c) == "Want"} |
                           {c for c, v in t.items() if v == "Want" and c not in C.CATEGORIES})


def rename_category(old: str, new: str):
    new = new.strip()
    if not new or old in C.CATEGORIES:
        raise ValueError("Only your own categories can be renamed.")
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO custom_categories VALUES (?)", (new,))
        con.execute("DELETE FROM custom_categories WHERE name=?", (old,))
        con.execute("UPDATE transactions SET category=? WHERE category=?", (new, old))
        con.execute("UPDATE rules SET category=? WHERE category=?", (new, old))
        con.execute("UPDATE budgets SET category=? WHERE category=?", (new, old))
    t = get_cat_types()
    if old in t:
        t[new] = t.pop(old)
        set_cat_types(t)


def delete_category(name: str):
    if name in C.CATEGORIES:
        raise ValueError("Built-in categories can't be deleted.")
    with connect() as con:
        con.execute("DELETE FROM custom_categories WHERE name=?", (name,))
        con.execute("UPDATE transactions SET category='Other', sub='', manual=0 WHERE category=?", (name,))
        con.execute("DELETE FROM rules WHERE category=?", (name,))
        con.execute("DELETE FROM budgets WHERE category=?", (name,))
    recategorize()


def custom_categories() -> list[str]:
    with connect() as con:
        return [r[0] for r in con.execute("SELECT name FROM custom_categories ORDER BY name")]


def health() -> dict:
    """Quick self-check numbers shown on the Customise page."""
    df = transactions()
    if df.empty:
        return {}
    return {"transactions": len(df), "statements": len(statements()),
            "salary_rows": int(((df["category"] == "Income") & (df["sub"] == "Salary")).sum()),
            "invest_rows": int((df["category"] == "Investments").sum()),
            "uncategorised": int(df["category"].isin(["Other"]).sum()),
            "transfers_in": int(((df["category"] == "Transfers") & (df["amount"] > 0)).sum())}
