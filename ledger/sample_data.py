"""Generates a fake bank statement so you can try the app without real data."""
import csv
import io
import random
from datetime import date, timedelta


def sample_statement_csv(seed=7) -> bytes:
    rnd = random.Random(seed)
    tx = []
    start = date(2026, 6, 1)
    for m in range(6):
        y, mo = 2026, 6 + m
        d = lambda day: date(y, mo, min(day, 28))
        tx.append((d(1), "NEFT CR-HDFC0000123-ACME TECHNOLOGIES PVT LTD-SALARY JUN", 0, 95000))
        tx.append((d(3), "IMPS-416512345678-RAMESH KUMAR LANDLORD-RENT", 28000, 0))
        tx.append((d(5), "UPI-NETFLIX-netflix@icici-ICIC0000001-412345678901-NETFLIX SUBSCRIPTION", 649, 0))
        tx.append((d(7), "UPI-SPOTIFY INDIA-spotify@ybl-YESB0YBLUPI-412398765432-SPOTIFY", 119, 0))
        tx.append((d(10), "ACH D- ZERODHA BROKING-SIP MANDATE", 10000, 0))
        tx.append((d(12), "UPI-AIRTEL-airtelpayments@airtel-AIRP0000001-POSTPAID BILL", 599 + (100 if m >= 4 else 0), 0))
        tx.append((d(15), "BILLPAY BESCOM ELECTRICITY BILL", rnd.randint(1100, 1900), 0))
        tx.append((d(18), "NACH-HDFC LIFE INSURANCE PREMIUM", 2500, 0))
        tx.append((d(20), "CRED CLUB CREDIT CARD BILL PAYMENT", rnd.randint(8000, 15000), 0))
        tx.append((d(28), "CREDIT INTEREST CAPITALISED SB INT", 0, rnd.randint(80, 140)))
        for _ in range(rnd.randint(8, 12) + (6 if m >= 4 else 0)):   # food spikes in later months
            day = rnd.randint(1, 28)
            who = rnd.choice(["SWIGGY", "ZOMATO", "STARBUCKS COFFEE", "DOMINOS PIZZA"])
            tx.append((d(day), f"UPI-{who}-{who.split()[0].lower()}@icici-ICIC0001234-4{rnd.randint(10**10, 10**11)}-ORDER",
                       rnd.randint(180, 900), 0))
        for _ in range(rnd.randint(3, 5)):
            tx.append((d(rnd.randint(1, 28)), f"UPI-BLINKIT-blinkit@hdfcbank-HDFC0000001-4{rnd.randint(10**10, 10**11)}-GROCERY",
                       rnd.randint(400, 1800), 0))
        for _ in range(rnd.randint(4, 7)):
            tx.append((d(rnd.randint(1, 28)), f"UPI-UBER INDIA-uber@axisbank-UTIB0000001-4{rnd.randint(10**10, 10**11)}-TRIP",
                       rnd.randint(150, 600), 0))
        for _ in range(rnd.randint(1, 3)):
            tx.append((d(rnd.randint(1, 28)), f"POS 4123XXXXXXXX9876 AMAZON PAY INDIA PVT", rnd.randint(500, 4000), 0))
        tx.append((d(rnd.randint(1, 28)), "NWD-416XXXXXX1234-ATM CASH WDL MUMBAI", rnd.choice([2000, 3000, 5000]), 0))
        tx.append((d(rnd.randint(1, 28)), f"UPI-PRIYA SHARMA-priya.s@okaxis-UTIB0000002-4{rnd.randint(10**10, 10**11)}-DINNER SPLIT",
                   rnd.randint(300, 1500), 0))
        tx.append((d(rnd.randint(1, 28)), "SMS ALERT CHARGES QTR", 15 if mo in (6, 9) else 0, 0))
    # one-off events
    tx.append((date(2026, 9, 14), "POS 4123XXXXXXXX9876 USD 54.99 ADOBE SYSTEMS INTL", 4720, 0))
    tx.append((date(2026, 9, 14), "DCC MARKUP FEE ON INTL TXN", 165, 0))
    tx.append((date(2026, 9, 14), "IGST ON DCC MARKUP FEE", 30, 0))
    tx.append((date(2026, 10, 8), "POS 4123XXXXXXXX9876 CROMA ELECTRONICS - LAPTOP", 72500, 0))
    tx.append((date(2026, 10, 22), "UPI-SWIGGY-swiggy@icici-ICIC0001234-412349999999-ORDER", 642, 0))
    tx.append((date(2026, 10, 22), "UPI-SWIGGY-swiggy@icici-ICIC0001234-412349999998-ORDER", 642, 0))
    tx.append((date(2026, 11, 2), "UPI-AMAZON-amazon@apl-UTIB0000003-412340000001-REFUND", 0, 1299))
    tx = [t for t in tx if t[2] or t[3]]
    tx.sort(key=lambda t: t[0])

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["SAMPLE BANK LTD"])
    w.writerow(["Statement of account for: TEST USER", "", "Account No: XXXXXXXX4321"])
    w.writerow([])
    w.writerow(["Date", "Narration", "Chq./Ref.No.", "Value Dt", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"])
    bal = 150000.0
    for dt, narr, dr, cr in tx:
        bal += cr - dr
        w.writerow([dt.strftime("%d/%m/%y"), narr, f"{rnd.randint(10**11, 10**12)}", dt.strftime("%d/%m/%y"),
                    f"{dr:,.2f}" if dr else "", f"{cr:,.2f}" if cr else "", f"{bal:,.2f}"])
    w.writerow([])
    w.writerow(["STATEMENT SUMMARY"])
    return buf.getvalue().encode()


def sample_card_csv(seed=11) -> bytes:
    rnd = random.Random(seed)
    tx = []
    for m in range(6):
        mo = 6 + m
        d = lambda day: date(2026, mo, min(day, 28))
        for _ in range(rnd.randint(2, 4)):
            tx.append((d(rnd.randint(1, 28)), rnd.choice(["AMAZON PAY INDIA", "MYNTRA DESIGNS", "FLIPKART INTERNET",
                                                          "DECATHLON SPORTS"]), rnd.randint(600, 4500), ""))
        tx.append((d(9), "APPLE.COM/BILL ICLOUD", 75, ""))
        tx.append((d(rnd.randint(1, 28)), "MAKEMYTRIP INDIA PVT LTD" if m % 2 else "UBER INDIA SYSTEMS",
                   rnd.randint(400, 6000), ""))
        tx.append((d(18), "PAYMENT RECEIVED - THANK YOU", rnd.randint(8000, 15000), "Cr"))
    tx += [(date(2026, 7, 2), "ANNUAL FEE", 999, ""), (date(2026, 7, 2), "IGST ON ANNUAL FEE", 179.82, ""),
           (date(2026, 9, 3), "LATE PAYMENT FEE", 750, ""), (date(2026, 9, 3), "FINANCE CHARGES", 1284.5, ""),
           (date(2026, 9, 3), "IGST ON LATE PAYMENT FEE", 135, ""),
           (date(2026, 10, 29), "GRAB BANGKOK THB 450.00", 1105.2, ""),
           (date(2026, 10, 29), "CROSS CURRENCY MARKUP", 38.68, ""), (date(2026, 10, 29), "GST ON MARKUP", 6.96, ""),
           (date(2026, 10, 30), "7-ELEVEN BANGKOK THB 260.00", 638.6, ""),
           (date(2026, 11, 5), "CASHBACK CREDIT", 450, "Cr")]
    tx.sort(key=lambda t: t[0])
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["SAMPLE BANK CREDIT CARD STATEMENT"])
    w.writerow(["Card No: XXXX XXXX XXXX 9876", "Total Amount Due", "12,345.00"])
    w.writerow([])
    w.writerow(["Date", "Transaction Details", "Amount (INR)"])
    for dt, desc, amt, cr in tx:
        w.writerow([dt.strftime("%d/%m/%Y"), desc, f"{amt:,.2f}" + (f" {cr}" if cr else "")])
    return buf.getvalue().encode()
