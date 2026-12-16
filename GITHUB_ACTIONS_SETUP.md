# Cloud Automation Setup Guide (GitHub Actions + Gemini + GitHub Pages)

This runs your **9:00 AM & 6:00 PM IST** SAP BTP Integration Suite job search automatically in GitHub's cloud even when your laptop is shut down, and publishes your live mobile dashboard via GitHub Pages.

> **Privacy Note:** `.gitignore` automatically excludes `Profile.docx`, `Profile_ATS.docx`, and `job_search_profile.md` so your phone number, email, and CTC details are never uploaded if you use a public repo for free GitHub Pages.

---

## Step 1: Get Your Free Gemini API Key
1. Open [Google AI Studio](https://aistudio.google.com/apikey) and sign in with your Google account.
2. Click **Create API key** and copy the key.

## Step 2: Create a GitHub Repository & Upload Files
1. Sign in to [GitHub](https://github.com/) and click **New repository** (name it e.g. `sap-cpi-job-tracker`).
   - *Note:* Free personal GitHub Pages requires a **Public** repository (do **not** upload `Profile.docx`, `Profile_ATS.docx`, or `job_search_profile.md` if public).
   - If you keep the repository **Private**, GitHub Actions still runs for free and you can inspect `job_tracker.csv` and the 9-column Daily Report in the **Actions** tab.
2. Upload these items from `D:\AI\AntiGravity\SAP Career Hub`:
   - `.github/workflows/daily-job-search.yml`
   - `scripts/cloud_job_search.py`
   - `requirements.txt`
   - `job_tracker.csv`
   - `job_dashboard.html`
   - `index.html`
   - `.gitignore`

## Step 3: Add Your Gemini API Key Secret
1. In your GitHub repo, open **Settings → Secrets and variables → Actions**.
2. Click **New repository secret**:
   - **Name:** `GEMINI_API_KEY`
   - **Value:** *(paste your Google AI Studio key)*
3. *(Optional)* To also search Naukri, LinkedIn, Indeed, Glassdoor, Foundit, Instahyre, Hirist, and Cutshort from the cloud via Google Search API, add an optional `SERPER_API_KEY` secret from [serper.dev](https://serper.dev).

## Step 4: Enable GitHub Pages (For Live Mobile Dashboard URL)
1. In your GitHub repo, open **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **GitHub Actions**.

## Step 5: Test Run Right Now
1. Open the **Actions** tab → click **Daily SAP BTP Job Search**.
2. Click **Run workflow** → **Run workflow**.
3. Once green:
   - Click the run to see your **9-column Daily Report** right in the summary.
   - Open your live dashboard link (`https://<your-github-username>.github.io/<repo-name>/`) on your phone or share it!
