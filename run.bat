@echo off
cd /d "%~dp0"
if not exist .venv (
  echo First run: setting things up - takes a couple of minutes...
  python -m venv .venv
  .venv\Scripts\python -m pip install -q --upgrade pip
  .venv\Scripts\pip install -q -r requirements.txt
)
.venv\Scripts\streamlit run app.py
pause
