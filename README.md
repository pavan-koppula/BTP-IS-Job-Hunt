# BTPIS Job Hunt — SAP Career Hub

Automated tracking, daily cloud discovery, and interactive dashboard for **SAP BTP Integration Suite / SAP CPI** vacancies across India (Full-time & Contract, 3–4 years experience target).

## What's Inside
- **`index.html` / `job_dashboard.html`** — Interactive dashboard (`Vaikuntha OS`) with Match Level grouping, status tracking, CSV import/export, and GitHub Pages support.
- **`job_tracker.csv`** — Persistent CSV tracker of deduplicated vacancies and application statuses.
- **`scripts/cloud_job_search.py`** — Scheduled Python discovery & Gemini classification pipeline that updates the tracker, dashboard, and `daily_reports/`.
- **`.github/workflows/daily-job-search.yml`** — GitHub Actions workflow running twice daily (**9:00 AM & 6:00 PM IST**) and publishing the live dashboard to GitHub Pages.

## Setup
See [GITHUB_ACTIONS_SETUP.md](GITHUB_ACTIONS_SETUP.md) for configuring `GEMINI_API_KEY`, optional `SERPER_API_KEY`, and GitHub Pages.
