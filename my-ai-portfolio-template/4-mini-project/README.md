# TrainTrack workout progress

Prepared by **Dineshkumar | T.I.M.E. Placement Training**

## Problem and dataset source

TrainTrack accepts a workout CSV and displays weekly training metrics, exercise progress charts, personal bests, a weekly progress summary, and a next-week plan. The bundled example at `data/sample_workout_log.csv` is copied from the `workout_log.csv` supplied with this project; do not upload real personal or confidential workout data.

Required CSV columns:

`date, exercise, sets, reps, weight_kg, duration_min, effort`

The app validates these columns and their values before displaying metrics. Rep volume is calculated locally as `sets × reps`; activity duration and weight-based personal bests are tracked separately. Training consistency is the number of distinct dates with logged activity in the selected calendar week.

## AI workflow and prompts

The app uses Groq only for optional natural-language summaries and plan drafts. It sends aggregate weekly metrics to the summary prompt and only the exercise names, per-exercise baseline volume, plan cap, and typical set count needed for the plan. It never sends the complete CSV or the optional check-in text. All totals, comparisons, dates, validation, charts, and personal-best calculations are performed in pandas/Python, not by the model.

The next-week plan is requested as a JSON array with `day`, `exercise`, `sets`, and `reps`. The app validates the output and enforces a per-exercise cap of `floor(selected-week rep volume × 1.10)` in code. If Groq is not configured, fails, or returns invalid data, the UI explains the issue and uses a local summary/plan fallback where a selected-week baseline exists. A missed or time-only week does not receive a progression plan. A first week without history is explicitly identified as lacking a baseline.

Prompt files:

- `prompts/weekly_summary.txt`
- `prompts/next_week_plan.txt`

**Model:** `llama-3.3-70b-versatile` by default. Override with `GROQ_MODEL` if needed.

## Setup

1. Install Python 3.10 or later.
2. Install dependencies: `pip install -r requirements.txt`.
3. Configure `GROQ_API_KEY` in `.env` (copy `.env.example`) or in Streamlit secrets. Never commit a real key. Groq is optional for local metrics and fallback output.
4. Start locally with `streamlit run app.py`.

For Streamlit Community Cloud, deploy this repository with `app.py` as the entry point and add `GROQ_API_KEY` under the app's **Settings → Secrets**. Do not put credentials in the repository.

## Testing and improvement

See [`test-log.md`](./test-log.md). Tests were **not run** and the prompt change/re-test has **not been completed**, per the user's instruction not to run the app or tests. The test log contains proposed cases, not test results. Run at least ten inputs, make exactly one prompt change, re-test, and record observed pass/fail results before submission.

## Responsible AI checks

- The UI warns users not to upload real personal, health, or confidential information.
- The optional check-in is not sent to Groq; pain/injury-related text displays a note to consult a qualified professional.
- The prompts prohibit medical, injury, supplement, or treatment advice.
- AI output is treated as untrusted: the plan schema and exercise names are checked, and the 10% cap is enforced by code.
- The model does not calculate counts, totals, averages, or filters.

## Submission links and history

- **Live app:** Not deployed yet. Add the Streamlit Community Cloud URL after deployment.
- **GitHub repository:** Not configured in this workspace; add the repository URL after publishing.
- **Commit history:** This workspace was not a Git repository when work began. Initialize/publish it and create meaningful commits before submission.
