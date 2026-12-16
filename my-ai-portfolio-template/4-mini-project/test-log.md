# Test log

**Execution status: NOT RUN.** The app and tests were intentionally not run at the user's request. No pass/fail results are claimed. Run these checks locally before submission and replace each status with the observed result.

| # | Test input / scenario | Expected result | Status |
|---|---|---|---|
| 1 | Load the bundled sample CSV | Preview and dashboard render | NOT RUN |
| 2 | Upload an empty file | Clear empty-file error; no crash | NOT RUN |
| 3 | Upload headers with zero data rows | Clear no-workout-rows error | NOT RUN |
| 4 | Upload CSV missing `date` | Missing-column error names `date` | NOT RUN |
| 5 | Upload a row with an invalid date | Clear date-validation error | NOT RUN |
| 6 | Upload a row with non-numeric `sets` | Clear numeric-validation error | NOT RUN |
| 7 | Select the first active week, with no earlier logged week | Treat that week as the baseline; next-week plan remains within its 10% cap | NOT RUN |
| 8 | Select a week with no workouts after a logged week | No progression plan after the missed week | NOT RUN |
| 9 | Configure an unavailable Groq key / simulate API failure | Local summary and capped fallback plan with a UI warning | NOT RUN |
| 10 | Return malformed plan JSON or exceed a per-exercise cap | Clear invalid-output warning or adjusted plan; cap remains enforced | NOT RUN |
| 11 | Enter pain-related text in the check-in | Consult-a-professional note appears; notes are not sent to Groq | NOT RUN |

## Prompt change and re-test

**Status: NOT DONE.** No prompt change or re-test was performed because the user explicitly asked that tests not be run. After the first test run, make exactly one documented change to a file in `prompts/`, repeat the relevant test(s), and record whether the change helped based on observed results.
