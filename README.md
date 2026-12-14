# LocalLedger v2: private money analyzer

Bank and credit-card statements in, clean analysis out. **Everything stays on your computer**:
no cloud, no bank linking, no external AI, no tracking.

## Run
- **Windows:** double-click `run.bat`
- **Mac:** `./run.sh`

It opens at http://localhost:8501. Go to **Import & data** and drop in your statements, or click *Load sample data* to try it first.

## Pages
| Page | What you get |
|---|---|
| Overview | Received, spent, net saved, savings rate, avg/day and avg/month, bank balance, card spend, plus **Flags & suggestions** |
| Monthly review | Pick a month: where every rupee came from (counted or ignored), biggest money in/out, what changed vs last month |
| Spending | Categories with drill-down, monthly/quarterly trends, month-on-month changes, top 10 merchants, daily trend, weekday vs weekend, "wants" spending |
| Alerts | Duplicate charges, unusual transactions, every flag and suggestion |
| Recurring | Subscriptions, EMIs, insurance, SIPs, rent and bills. Shows yearly cost, price increases and next due date |
| Credit cards | Per card: spend, annual/joining fees, interest, late fees, GST, forex, cashback, and the **net cost of the card** |
| Charges & forex | All bank charges, GST on fees (kept separate so nothing is counted twice), forex markup, and international spend by currency |
| Income & savings | Salary, interest, cashback/refunds, monthly savings, cash flow, and **financial-year (Apr–Mar) summaries** |
| Budget | Category budgets (suggested from your history), plan vs actual, overspend warnings, savings target, 50/30/20 check |
| Ask | Plain-English questions answered from your data, with the transactions behind each answer. Works without AI |
| Calculator | Quick maths (understands %, k, L, Cr), EMI, SIP and goals, FD, forex true cost, and **What-if** on your own spending |
| Transactions | Search and fix categories (it learns per merchant), custom rules, custom categories, Excel export |
| Customise | Category types (need / want / not spending), add, rename or delete categories, salary and investment keywords and your own name (with live previews), rules, display, which flags to show |
| Import & data | Preview and fix rows before importing, duplicate detection, delete statements, backup/restore, delete all, app password |

## Privacy
- Data lives only in `data/ledger.db` (SQLite) inside this folder. Back it up from *Import & data → Settings & backup*.
- The server listens on 127.0.0.1 only, and usage statistics are off (`.streamlit/config.toml`).
- Optional local AI (Ollama / LM Studio) can only talk to `localhost`. It just rephrases answers; you don't need it.

## Tips
- CSV or Excel downloads from net banking are the most accurate. Locked PDFs: type the password before uploading.
- Import 3 or more months, ideally both your bank account and your credit cards. Card bill payments, SIPs and self-transfers are excluded from spending automatically, so the same money is never counted twice.
