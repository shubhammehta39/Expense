"""Transaction categorisation: built-in rules + your own rules (stored in the local database)."""
from __future__ import annotations

import re

import pandas as pd

# ---------------------------------------------------------------------------
# Category model
# ---------------------------------------------------------------------------
CATEGORIES = ["Food & Dining", "Groceries", "Shopping", "Travel", "Transportation", "Utilities",
              "Entertainment", "Healthcare", "Investments", "Insurance", "Rent", "Education", "EMI & Loans",
              "Bank Charges", "Taxes", "Forex", "Cash", "Income", "Transfers", "Self Transfer", "Credit Card Payment",
              "Other"]

# money moving between your own pockets → not spending, not income
NEUTRAL = {"Credit Card Payment", "Investments", "Self Transfer"}
NEEDS = {"Groceries", "Utilities", "Rent", "EMI & Loans", "Insurance", "Healthcare", "Transportation",
         "Education"}
LEAKAGE = {"Bank Charges", "Taxes", "Forex"}
DISCRETIONARY = {"Food & Dining", "Shopping", "Entertainment", "Travel"}

# (category, sub, keywords, direction)  direction: "in" credit only, "out" debit only, None both
RULES = [
    # --- money in
    ("Income", "Salary", ["salary", "sal cr", "payroll", "stipend", "bonus", "wages"], "in"),
    ("Income", "Interest", ["interest", "int.pd", "int pd", "int cr", "sb int", "fd int", "int.coll",
                            "int credit"], "in"),
    ("Investments", "", ["zerodha", "groww", "upstox", "kite", "mutual fund", "sip", "nps", "ppf",
                         "smallcase", "indmoney", "bse ltd", "nse clearing", "cams", "kfintech",
                         "angel one", "etmoney", "kuvera", "fixed deposit", "recurring deposit", "iccl",
                         "indian clearing", "dhan", "paytm money", "motilal", "motilal oswal", "mosl", "angel one", "angelone",
                         "angel broking", "angel one ltd", "angel one limited", "angel securities"], None),
    ("Income", "Cashback", ["cashback", "cash back", "reward", "rewards", "points redemption"], "in"),
    ("Income", "Refund", ["refund", "reversal", "reversed", "chargeback", "rev"], "in"),
    # --- own money moving around
    ("Credit Card Payment", "", ["credit card", "cc payment", "card payment", "cred club", "cred",
                                 "payment received", "bbps payment", "payment - thank you", "thank you",
                                 "cc bill", "card bill", "card dues", "supercard"], None),
    ("Self Transfer", "", ["self", "own account", "to self", "sweep", "own a/c", "own acc"], None),
    # --- taxes (GST on bank fees kept separate from other taxes so nothing is double counted)
    ("Taxes", "GST on bank fees", ["igst", "cgst", "sgst", "gst", "service tax"], None),
    ("Taxes", "TDS", ["tds", "tax deducted"], None),
    ("Taxes", "Other tax", ["income tax", "advance tax", "vat", "stamp duty", "excise duty", "tax"], None),
    # --- forex
    ("Forex", "Intl transaction fee", ["international transaction fee", "intl txn fee", "intl fee",
                                       "intl transaction fee", "overseas transaction fee",
                                       "foreign transaction fee"], None),
    ("Forex", "Markup", ["markup", "mark up", "forex", "cross currency", "dcc", "currency conversion",
                         "foreign currency", "fx fee", "conversion fee"], None),
    # --- bank charges
    ("Bank Charges", "Late fee", ["late fee", "late payment", "overdue charges", "late charges"], None),
    ("Bank Charges", "Interest charged", ["finance charge", "finance charges", "interest charged",
                                          "retail interest", "interest", "overlimit"], "out"),
    ("Bank Charges", "Annual fee", ["annual fee", "renewal fee", "annual charges", "membership fee"], None),
    ("Bank Charges", "Joining fee", ["joining fee"], None),
    ("Bank Charges", "ATM fee", ["atm fee", "atm charges", "atm chg", "atm wdl chg", "non-home atm",
                                 "other bank atm", "atm txn chg"], None),
    ("Bank Charges", "Maintenance", ["min bal", "minimum balance", "non maintenance", "amc",
                                     "maintenance charges", "ledger fee", "account keeping", "monthly fee",
                                     "service fee", "folio"], None),
    ("Bank Charges", "Card fee", ["card fee", "debit card fee", "card replacement", "card issuance",
                                  "debit card annual"], None),
    ("Bank Charges", "SMS / alerts", ["sms alert", "sms charges", "sms chg"], None),
    # --- investing & obligations
    ("Insurance", "", ["lic", "insurance", "policybazaar", "hdfc life", "icici pru", "star health", "acko",
                       "digit", "jubilee", "britam", "sanlam", "max life", "tata aia", "bajaj allianz",
                       "niva bupa", "care health"], "out"),
    ("Entertainment", "Streaming", ["netflix", "spotify", "prime video", "amazon prime", "hotstar",
                                    "disney", "youtube", "sonyliv", "zee5", "jiocinema", "showmax",
                                    "apple music", "gaana", "wynk", "audible"], "out"),
    ("Entertainment", "Apps & software", ["google play", "apple.com", "apple services", "icloud",
                                          "chatgpt", "openai", "anthropic", "claude.ai", "microsoft",
                                          "adobe", "linkedin", "notion", "canva", "github", "dropbox",
                                          "kindle", "google one", "google storage"], "out"),
    ("EMI & Loans", "", ["emi", "loan", "nach", "ach d", "ecs", "bajaj finance", "home credit", "lazypay",
                         "simpl", "slice", "kreditbee", "navi", "mandate"], None),
    # --- everyday spending
    ("Food & Dining", "Delivery", ["swiggy", "zomato", "eatfit", "faasos", "box8", "eatsure"], "out"),
    ("Food & Dining", "Eating out", ["dominos", "domino's", "mcdonald", "kfc", "pizza", "restaurant",
                                     "cafe", "starbucks", "burger", "chaayos", "haldiram", "barbeque",
                                     "biryani", "food", "dining", "bakery", "eatery", "kitchen", "dhaba",
                                     "java house", "artcaffe", "chicken", "coffee", "tea", "bar", "pub",
                                     "brewery", "bistro", "lounge"], "out"),
    ("Groceries", "", ["bigbasket", "blinkit", "zepto", "grofers", "dmart", "jiomart", "instamart",
                       "reliance fresh", "more retail", "nature's basket", "spencer", "grocery",
                       "groceries", "supermarket", "kirana", "carrefour", "naivas", "quickmart",
                       "shoprite", "vegetable", "fruits", "milk", "dairy", "country delight", "milkbasket"],
     "out"),
    ("Transportation", "Fuel", ["petrol", "fuel", "hpcl", "bpcl", "iocl", "indian oil", "bharat petroleum",
                                "hp pay", "shell", "totalenergies", "puma energy", "filling station",
                                "diesel"], "out"),
    ("Transportation", "Cabs", ["uber", "ola", "rapido", "bolt", "little cab", "yango", "namma yatri",
                                "blusmart", "cab", "taxi", "auto rickshaw"], "out"),
    ("Transportation", "Metro / bus", ["metro", "bmtc", "best bus", "dmrc", "mmrc", "bus"], "out"),
    ("Transportation", "Tolls & parking", ["fastag", "parking", "toll"], "out"),
    ("Travel", "Flights", ["indigo", "air india", "vistara", "spicejet", "akasa", "emirates", "qatar",
                           "kenya airways", "precision air", "air tanzania", "airline", "airways", "flight",
                           "thai airways", "airasia", "etihad"], "out"),
    ("Travel", "Hotels", ["airbnb", "booking.com", "oyo", "agoda", "hotel", "resort", "hostel", "treebo",
                          "fabhotels"], "out"),
    ("Travel", "Trains & buses", ["irctc", "redbus", "abhibus"], "out"),
    ("Travel", "Bookings", ["makemytrip", "goibibo", "cleartrip", "yatra", "ixigo", "expedia", "easemytrip"],
     "out"),
    ("Utilities", "Mobile & internet", ["airtel", "jio", "vodafone", "vi recharge", "bsnl", "act fibernet",
                                        "hathway", "recharge", "safaricom", "vodacom", "tigo", "halotel",
                                        "zuku", "broadband", "postpaid", "prepaid", "excitel"], "out"),
    ("Utilities", "Electricity", ["electricity", "bescom", "msedcl", "tata power", "adani electricity",
                                  "bses", "kplc", "tanesco", "luku", "umeme", "torrent power", "power"], "out"),
    ("Utilities", "Gas & water", ["water bill", "gas bill", "mahanagar gas", "indane", "hp gas", "bharatgas",
                                  "dawasa", "igl", "water"], "out"),
    ("Utilities", "DTH & bills", ["dth", "tata play", "sun direct", "dish tv", "bill pay", "billdesk",
                                  "utility"], "out"),
    ("Shopping", "", ["amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "tata cliq", "croma",
                      "reliance digital", "ikea", "decathlon", "lifestyle", "westside", "shoppers stop",
                      "zara", "uniqlo", "mall", "store", "mart", "retail", "fashion", "electronics", "jumia",
                      "apple store", "pantaloons", "max fashion", "trends"], "out"),
    ("Entertainment", "Movies & events", ["bookmyshow", "pvr", "inox", "cinepolis", "movie", "cinema",
                                          "concert", "event", "district"], "out"),
    ("Entertainment", "Gaming", ["steam", "playstation", "xbox", "dream11", "mpl", "winzo"], "out"),
    ("Healthcare", "Pharmacy", ["pharmacy", "medplus", "netmeds", "pharmeasy", "1mg", "chemist",
                                "apollo pharmacy"], "out"),
    ("Healthcare", "Doctor & hospital", ["apollo", "practo", "hospital", "clinic", "diagnostic", "lab",
                                         "dental", "medical", "doctor", "thyrocare", "lal path"], "out"),
    ("Healthcare", "Fitness", ["healthkart", "cult.fit", "cultfit", "gym", "fitness"], "out"),
    ("Education", "", ["udemy", "coursera", "byju", "unacademy", "school", "college", "university",
                       "tuition", "course", "exam", "books", "imsindia", "time education",
                       "career launcher", "cl educate", "upgrad", "simplilearn"], "out"),
    ("Rent", "", ["rent", "nobroker", "nestaway", "society", "housing", "landlord", "apartment", "pg"], "out"),
    ("Cash", "ATM", ["atm", "cash wdl", "cash withdrawal", "nwd", "awd", "atw", "cwdr", "cash"], "out"),
    # generic bank charges last so merchant names win first
    ("Bank Charges", "Other charges", ["charges", "charge", "chrg", "chg", "penalty", "commission", "levy",
                                       "processing fee", "fee", "fees"], "out"),
    ("Transfers", "Wallet / mobile money", ["paytm", "phonepe wallet", "mobikwik", "mpesa", "m-pesa",
                                            "airtel money", "tigo pesa", "amazon pay", "wallet"], None),
]

_COMPILED = [(c, s, re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(k) for k in kws) + r")(?![a-z0-9])"), d)
             for c, s, kws, d in RULES]
_TRANSFER = re.compile(r"(?<![a-z])(upi|neft|imps|rtgs|transfer|trf|ift|fund trf|p2p|p2a|mmt|by clg|"
                       r"to clg)(?![a-z])")

CURRENCIES = ("USD|EUR|GBP|AED|SGD|THB|KES|TZS|UGX|JPY|AUD|CAD|CHF|MYR|ZAR|CNY|HKD|QAR|SAR|OMR|NZD|"
              "IDR|LKR|NPR|BDT|RWF|ETB|VND|KRW|TRY")
_FX = re.compile(r"(?<![A-Z])(" + CURRENCIES + r")\s?([\d,]+(?:\.\d{1,2})?)\b")
_INTL = re.compile(r"(?i)\b(intl|international|foreign|overseas|cross border)\b")

# ---------------------------------------------------------------------------
# Merchant names
# ---------------------------------------------------------------------------
_STOP = set("""upi dr cr p2a p2m neft imps rtgs pos ecom nach ach mmt vps ib mb to from by trf transfer payment
paid via ref txn inb bil onl pca purchase debit credit card int the ltd pvt private limited india bank yesb icic
hdfc sbin utib kkbk ybl okaxis okicici oksbi okhdfcbank axl ibl apl paytm yesbank icici axis sbi kotak idfc
rbl indusind collect request pay mandate autopay web www com net intl international visa master rupay
mastercard debitcard creditcard txnid emi pymt pmt online dt date not provided na null none mumbai delhi
bangalore bengaluru chennai pune hyderabad noida gurgaon gurugram kolkata nairobi dar salaam kampala inr usd kes
tzs ugx aed thb ins and for with sent received order trip grocery subscription bill billpay nwd wdl qtr clg
tpt fund fundtransfer upiintent intent oksbi okhdfc axisbank hdfcbank sbiupi paying state financ finance
co op rep cooperative small securities yes""".split())


def merchant_of(desc: str) -> str:
    d = str(desc).lower()
    d = re.sub(r"([a-z0-9.\-_]+)@[a-z]+", r"\1", d)
    d = re.sub(r"\b[a-z]{4}0[a-z0-9]{6}\b", " ", d)          # IFSC codes
    d = re.sub(r"\b[0-9x*]{6,}\b", " ", d)                     # masked numbers
    words, seen = [], set()
    for t in re.split(r"[^a-z&']+", d):
        if len(t) < 3 or t in _STOP or t in seen or re.search(r"\d", t) or "bank" in t:
            continue
        if words and (t.startswith(words[0]) or words[0].startswith(t)):
            continue
        seen.add(t)
        words.append(t)
        if len(words) == 2:
            break
    return " ".join(words).title() if words else f"{mode_of(desc)} payment"


_MODES = [("UPI", r"\bupi"), ("IMPS", r"\bimps"), ("NEFT", r"\bneft"), ("RTGS", r"\brtgs"), ("ATM", r"\batm|\bnwd\b|cash wdl"),
          ("Auto-debit", r"\bnach|\bach\b|\becs\b|mandate|si-|standing instruction"),
          ("Card", r"\bpos\b|\becom\b|\bvps\b|card"), ("Cheque", r"\bchq|cheque|\bclg\b"),
          ("Mobile money", r"m-?pesa|airtel money|tigo pesa")]


def mode_of(desc: str) -> str:
    d = str(desc).lower()
    for name, rx in _MODES:
        if re.search(rx, d):
            return name
    return "Other"


def currency_of(desc: str):
    m = _FX.search(str(desc).upper())
    if m:
        try:
            return m.group(1), float(m.group(2).replace(",", ""))
        except ValueError:
            return m.group(1), None
    if _INTL.search(str(desc)):
        return "FX", None
    return "", None


# ---------------------------------------------------------------------------
def keyword_regex(text: str):
    """'TDF, Digital Fifth' -> regex matching any word that STARTS with a keyword (TDF matches TDFS3, TDFSALARY)."""
    kws = [k.strip().lower() for k in str(text or "").split(",") if k.strip()]
    # short codes like "TDF" may carry a suffix such as S3 (TDFS3) but not other letters (TDFOOD ≠ TDF)
    parts = [re.escape(k) + (r"s?\d*(?![a-z])" if len(k) < 5 else "") for k in kws]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")") if kws else None


def _invest_sub(d: str, amount: float) -> str:
    if amount > 0:
        return "Withdrawal"
    return "SIP" if re.search(r"\bsip\b|mandate|\bnach\b|\bach\b|motilal|mutual fund", d) else "Added"


def categorize_one(desc: str, amount: float, merchant: str, rules: dict) -> tuple[str, str]:
    """rules: {"m:<merchant lower>": (cat, sub), "k:<keyword lower>": (cat, sub),
               "_salary": regex, "_invest": regex}"""
    d = str(desc).lower()
    if amount > 0 and ("mi:" + merchant.lower()) in rules:         # money-in rule for this payer
        return rules["mi:" + merchant.lower()]
    hit = rules.get("m:" + merchant.lower())
    if hit:
        return hit
    for key in sorted((k for k in rules if k.startswith("k:")), key=len, reverse=True):
        if key[2:] in d:
            return rules[key]
    is_in = amount > 0
    if rules.get("_self") is not None and rules["_self"].search(d):
        return "Self Transfer", ""
    if rules.get("_invest") is not None and rules["_invest"].search(d):
        return "Investments", _invest_sub(d, amount)
    if is_in and rules.get("_salary") is not None and rules["_salary"].search(d):
        return "Income", "Salary"
    for cat, sub, rx, direction in _COMPILED:
        if direction == "in" and not is_in:
            continue
        if rx.search(d):
            if cat == "Investments":
                return cat, _invest_sub(d, amount)
            if is_in and direction == "out":
                return ("Income", "Refund") if cat not in ("Bank Charges", "Cash") else ("Income", "Refund")
            return cat, sub
    if is_in:
        return ("Transfers", "From people") if _TRANSFER.search(d) else ("Income", "Other")
    return ("Transfers", "To people") if _TRANSFER.search(d) else ("Other", "")


def categorize(df: pd.DataFrame, rules: dict) -> pd.DataFrame:
    df = df.copy()
    if "merchant" not in df or df["merchant"].isna().any():
        df["merchant"] = df["description"].map(merchant_of)
    res = [categorize_one(d, a, m, rules) for d, a, m in zip(df["description"], df["amount"], df["merchant"])]
    df["category"] = [r[0] for r in res]
    df["sub"] = [r[1] for r in res]
    fx = df["description"].map(currency_of)
    df["currency"] = [f[0] for f in fx]
    df["fx_amount"] = [f[1] for f in fx]
    return df
