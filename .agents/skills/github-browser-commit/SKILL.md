---
name: github-browser-commit
description: >-
  Commit and push modified workspace files to the GitHub repository
  (pavan-koppula/BTP-IS-Job-Hunt) using the browser subagent when local git
  is unavailable, and trigger/verify the GitHub Actions workflow. Use when the
  user asks to push, commit, or upload latest code to Git/GitHub cloud.
---

# GitHub Browser Commit & Cloud Verification

Use this workflow when local `git` or `.git` is unavailable in `SAP Career Hub` and changes need to be committed to `https://github.com/pavan-koppula/BTP-IS-Job-Hunt` (`main` branch).

## Steps

1. **Run Local Pre-Checks (if Python is available)**
   - Run `python -m unittest discover -s tests -v` before uploading.
   - Ensure any JS parity probes in `.mjs` use `Object.defineProperty(globalThis, ...)` for `navigator`, `localStorage`, and `document` so they pass on both Deno (Windows) and Node.js 22+ (GitHub Actions Linux).

2. **Stage Modified Files for Browser Upload**
   - Copy only the modified/new files into `<Artifact Directory Path>/browser_sandbox/uploads/` using single-segment filenames (never stage inside the workspace).
   - Map each staged file to its target GitHub upload URL on `main`:
     - Root (`/`): `https://github.com/pavan-koppula/BTP-IS-Job-Hunt/upload/main` (`index.html`, `job_dashboard.html`, `job_tracker.csv`, etc.)
     - `scripts/`: `https://github.com/pavan-koppula/BTP-IS-Job-Hunt/upload/main/scripts` (`cloud_job_search.py`)
     - `.github/workflows/`: `https://github.com/pavan-koppula/BTP-IS-Job-Hunt/upload/main/.github/workflows` (`daily-job-search.yml`)
     - `tests/`: `https://github.com/pavan-koppula/BTP-IS-Job-Hunt/upload/main/tests` (`test_cloud_job_search.py`, `test_dashboard_and_e2e.py`)

3. **Upload & Commit via `browser` Subagent**
   - Invoke the `browser` subagent (`Model: "flash"`).
   - Instruct it to pause if GitHub sign-in is required, upload each batch using bare filenames from `browser_sandbox/uploads/`, and commit directly to `main` with clear commit messages.

4. **Verify on GitHub Actions (Optional / When Requested)**
   - Reuse the same `browser` subagent via `send_message` to open `https://github.com/pavan-koppula/BTP-IS-Job-Hunt/actions`, trigger `workflow_dispatch` on `Daily SAP BTP Job Search` (`daily-job-search.yml`) on `main`, and verify `Run unit tests` and `search-and-update` status.
