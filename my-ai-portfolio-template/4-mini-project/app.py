import hashlib
import json
import math
import os
import re
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from groq import APIError, Groq


ROOT = Path(__file__).resolve().parent
REQUIRED_COLUMNS = [
    "date",
    "exercise",
    "sets",
    "reps",
    "weight_kg",
    "duration_min",
    "effort",
]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DEFAULT_MODEL = "openai/gpt-oss-120b"
RETIRED_MODEL_REPLACEMENTS = {
    "llama-3.3-70b-versatile": DEFAULT_MODEL,
    "llama-3.1-8b-instant": "openai/gpt-oss-20b",
}


st.set_page_config(page_title="TrainTrack | Workout Progress", page_icon="📈", layout="wide")
load_dotenv(ROOT / ".env")
CONFIGURED_MODEL = os.getenv("GROQ_MODEL", DEFAULT_MODEL).strip()
MODEL = RETIRED_MODEL_REPLACEMENTS.get(CONFIGURED_MODEL, CONFIGURED_MODEL)
if MODEL != CONFIGURED_MODEL:
    st.warning(
        f"The configured Groq model '{CONFIGURED_MODEL}' has been retired. "
        f"Using '{MODEL}' instead; update GROQ_MODEL in your .env or Streamlit secrets."
    )


def get_api_key():
    key = os.getenv("GROQ_API_KEY", "").strip()
    if key:
        return key
    try:
        return str(st.secrets["GROQ_API_KEY"]).strip()
    except (KeyError, FileNotFoundError):
        return ""


def validate_workouts(frame):
    frame = frame.copy()
    frame.columns = [str(column).strip() for column in frame.columns]
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        return None, "Missing required columns: " + ", ".join(missing)
    if frame.empty:
        return None, "The CSV has headers but no workout rows."

    frame = frame[REQUIRED_COLUMNS].copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce", utc=True).dt.tz_localize(None)
    if frame["date"].isna().any():
        return None, "Some dates are blank or invalid. Use dates such as YYYY-MM-DD."
    frame["date"] = frame["date"].dt.normalize()
    frame["exercise"] = frame["exercise"].fillna("").astype(str).str.strip()
    if frame["exercise"].eq("").any():
        return None, "Every workout row must have an exercise name."

    numeric_columns = ["sets", "reps", "weight_kg", "duration_min", "effort"]
    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
        if frame[column].isna().any():
            return None, f"Column '{column}' contains a blank or non-numeric value."
    finite_values = frame[numeric_columns].apply(lambda column: column.map(math.isfinite))
    if not finite_values.all().all():
        return None, "Numeric columns must contain finite values."

    if (frame["sets"] < 1).any() or (frame["sets"] % 1 != 0).any():
        return None, "'sets' must be a positive whole number."
    if (frame["reps"] < 0).any() or (frame["reps"] % 1 != 0).any():
        return None, "'reps' must be a whole number greater than or equal to zero."
    if (frame[["weight_kg", "duration_min"]] < 0).any().any():
        return None, "'weight_kg' and 'duration_min' cannot be negative."
    if ((frame["effort"] < 1) | (frame["effort"] > 10)).any():
        return None, "'effort' must be between 1 and 10."

    frame["sets"] = frame["sets"].astype(int)
    frame["reps"] = frame["reps"].astype(int)
    frame["week_start"] = frame["date"] - pd.to_timedelta(frame["date"].dt.weekday, unit="D")
    frame["rep_volume"] = frame["sets"] * frame["reps"]
    return frame, None


def weekly_metrics(frame):
    return (
        frame.groupby("week_start")
        .agg(
            rep_volume=("rep_volume", "sum"),
            duration_minutes=("duration_min", "sum"),
            logged_entries=("exercise", "size"),
            training_days=("date", "nunique"),
        )
        .sort_index()
    )


def default_summary(current, previous):
    if current["logged_entries"] == 0:
        return "There are no workouts logged for this week yet. Your log is ready whenever you want to add activity."
    if previous is None or previous["logged_entries"] == 0:
        return (
            f"Great job recording {int(current['logged_entries'])} workout entries across "
            f"{int(current['training_days'])} training day(s). This gives you a useful baseline "
            "for comparing future weeks."
        )

    improvements = []
    if current["rep_volume"] > previous["rep_volume"]:
        improvements.append("rep volume increased")
    if current["training_days"] > previous["training_days"]:
        improvements.append("you trained on more days")
    if current["duration_minutes"] > previous["duration_minutes"]:
        improvements.append("logged activity time increased")
    if improvements:
        return (
            "Nice work showing progress this week: "
            + ", ".join(improvements)
            + ". Keep building at a pace that feels appropriate for you."
        )
    if current["rep_volume"] == previous["rep_volume"] and current["training_days"] == previous["training_days"]:
        return "You matched last week's rep volume and training-day count. Consistency is worth celebrating."
    return "Thanks for keeping your log up to date. A steady or lighter week still provides useful context for your progress."


def summary_payload(current, previous, week_start):
    current_metrics = {
        "week_start": week_start.strftime("%Y-%m-%d"),
        "logged_entries": int(current["logged_entries"]),
        "training_days": int(current["training_days"]),
        "rep_volume_sets_times_reps": int(current["rep_volume"]),
        "duration_minutes": round(float(current["duration_minutes"]), 1),
    }
    previous_metrics = None
    if previous is not None:
        previous_metrics = {
            "logged_entries": int(previous["logged_entries"]),
            "training_days": int(previous["training_days"]),
            "rep_volume_sets_times_reps": int(previous["rep_volume"]),
            "duration_minutes": round(float(previous["duration_minutes"]), 1),
        }
    return json.dumps(
        {"selected_week": current_metrics, "previous_calendar_week": previous_metrics},
        ensure_ascii=True,
    )


def plan_baselines(frame, week_start):
    selected = frame[frame["week_start"] == week_start]
    selected = selected[selected["rep_volume"] > 0]
    if selected.empty:
        return {}
    grouped = selected.groupby("exercise").agg(
        baseline_volume=("rep_volume", "sum"),
        typical_sets=("sets", "mean"),
    )
    baselines = {}
    for exercise, row in grouped.iterrows():
        volume = int(row["baseline_volume"])
        baselines[exercise] = {
            "baseline_volume": volume,
            "max_next_week_volume": math.floor(volume * 1.10),
            "typical_sets": max(1, min(5, int(round(row["typical_sets"])))),
        }
    return baselines


def fallback_plan(baselines):
    result = []
    for index, (exercise, baseline) in enumerate(baselines.items()):
        sets = baseline["typical_sets"]
        allowed_volume = baseline["max_next_week_volume"]
        reps = allowed_volume // sets
        if reps > 0:
            result.append(
                {"day": DAYS[index % len(DAYS)], "exercise": exercise, "sets": sets, "reps": reps}
            )
    return result


def validate_and_cap_plan(raw_text, baselines):
    parsed = json.loads(raw_text)
    if not isinstance(parsed, list):
        raise ValueError("The AI response must be a JSON array.")

    known_names = {name.casefold(): name for name in baselines}
    used_volume = {name: 0 for name in baselines}
    cleaned = []
    adjusted = False
    for item in parsed:
        if not isinstance(item, dict) or set(item) != {"day", "exercise", "sets", "reps"}:
            raise ValueError("Each plan item must contain only day, exercise, sets, and reps.")
        if not isinstance(item["day"], str) or item["day"].title() not in DAYS:
            raise ValueError("A plan item has an invalid day.")
        if not isinstance(item["exercise"], str):
            raise ValueError("A plan item has an invalid exercise.")
        exercise = known_names.get(item["exercise"].strip().casefold())
        if exercise is None:
            raise ValueError("The plan included an exercise without a selected-week baseline.")
        sets, reps = item["sets"], item["reps"]
        if (
            isinstance(sets, bool)
            or isinstance(reps, bool)
            or not isinstance(sets, int)
            or not isinstance(reps, int)
            or not 1 <= sets <= 10
            or not 1 <= reps <= 100
        ):
            raise ValueError("Plan sets and reps must be positive whole numbers within safe display limits.")

        remaining = baselines[exercise]["max_next_week_volume"] - used_volume[exercise]
        capped_reps = min(reps, remaining // sets)
        if capped_reps < 1:
            adjusted = True
            continue
        if capped_reps != reps:
            adjusted = True
        used_volume[exercise] += sets * capped_reps
        cleaned.append(
            {
                "day": item["day"].title(),
                "exercise": exercise,
                "sets": sets,
                "reps": capped_reps,
            }
        )

    if not cleaned and baselines:
        raise ValueError("The AI response did not contain a usable plan within the volume limits.")
    return cleaned, adjusted


def load_prompt(prompt_name):
    return (ROOT / "prompts" / prompt_name).read_text(encoding="utf-8")


def add_groq_debug_entry(entry):
    entries = st.session_state.setdefault("groq_debug_log", [])
    entries.append(entry)
    st.session_state["groq_debug_log"] = entries[-10:]


def record_groq_response(prompt_name, response):
    choices = []
    for choice in getattr(response, "choices", []) or []:
        message = getattr(choice, "message", None)
        choices.append(
            {
                "index": getattr(choice, "index", None),
                "finish_reason": getattr(choice, "finish_reason", None),
                "message": {
                    "role": getattr(message, "role", None),
                    "content": getattr(message, "content", None),
                    "refusal": getattr(message, "refusal", None),
                },
            }
        )

    usage = getattr(response, "usage", None)
    add_groq_debug_entry(
        {
            "call": prompt_name,
            "response": {
                "id": getattr(response, "id", None),
                "model": getattr(response, "model", None),
                "created": getattr(response, "created", None),
                "system_fingerprint": getattr(response, "system_fingerprint", None),
                "service_tier": getattr(response, "service_tier", None),
                "choices": choices,
                "usage": {
                    "prompt_tokens": getattr(usage, "prompt_tokens", None),
                    "completion_tokens": getattr(usage, "completion_tokens", None),
                    "total_tokens": getattr(usage, "total_tokens", None),
                },
            },
        }
    )


def record_groq_error(prompt_name, error):
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        body = body.get("error", body)
        if isinstance(body, dict):
            body = {
                key: body[key]
                for key in ("message", "type", "code", "param")
                if key in body
            }
    else:
        body = None

    add_groq_debug_entry(
        {
            "call": prompt_name,
            "error": {
                "type": type(error).__name__,
                "message": str(error),
                "status_code": getattr(error, "status_code", None),
                "request_id": getattr(error, "request_id", None),
                "body": body,
            },
        }
    )


def ask_groq(client, prompt_name, payload, max_completion_tokens):
    prompt = load_prompt(prompt_name).replace("{{DATA}}", payload)
    response = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3,
        max_completion_tokens=max_completion_tokens,
        reasoning_effort="low",
    )
    record_groq_response(prompt_name, response)
    if not response.choices:
        raise ValueError("Groq returned no response choices.")
    try:
        choice = response.choices[0]
        content = choice.message.content
    except (AttributeError, IndexError, TypeError):
        raise ValueError("Groq returned an invalid response structure.")
    if not isinstance(content, str) or not content.strip():
        finish_reason = getattr(choice, "finish_reason", None) or "not provided"
        completion_tokens = getattr(getattr(response, "usage", None), "completion_tokens", None)
        token_detail = (
            f"; completion tokens: {completion_tokens}"
            if completion_tokens is not None
            else ""
        )
        raise ValueError(
            f"Groq model '{MODEL}' returned no text "
            f"(finish reason: {finish_reason}{token_detail})."
        )
    return content.strip()


def personal_bests(frame):
    results = []
    for exercise, rows in frame.groupby("exercise", sort=True):
        weighted = rows[rows["weight_kg"] > 0]
        if not weighted.empty:
            best = weighted.loc[weighted["weight_kg"].idxmax()]
            results.append(
                {
                    "Exercise": exercise,
                    "Personal best": f"{best['weight_kg']:g} kg",
                    "Date": best["date"].date(),
                }
            )
        rep_rows = rows[rows["reps"] > 0]
        if not rep_rows.empty:
            best = rep_rows.loc[rep_rows["reps"].idxmax()]
            results.append(
                {
                    "Exercise": exercise,
                    "Personal best": f"{int(best['reps'])} reps/set",
                    "Date": best["date"].date(),
                }
            )
        timed = rows[rows["duration_min"] > 0]
        if not timed.empty:
            best = timed.loc[timed["duration_min"].idxmax()]
            results.append(
                {
                    "Exercise": exercise,
                    "Personal best": f"{best['duration_min']:g} min",
                    "Date": best["date"].date(),
                }
            )
    return pd.DataFrame(results)


def load_uploaded_csv(uploaded_file):
    try:
        return pd.read_csv(uploaded_file), None
    except pd.errors.EmptyDataError:
        return None, "The uploaded CSV is empty."
    except (pd.errors.ParserError, UnicodeDecodeError) as error:
        return None, f"Could not read this CSV: {error}"


st.title("TrainTrack")
st.caption("A private-by-default workout log for tracking progress and planning a measured next week.")
st.warning(
    "Use sample or synthetic data only. Do not upload real personal, health, or confidential information. "
    "When configured, only aggregated weekly metrics and the exercise names needed for planning are sent to Groq."
)

uploaded = st.file_uploader("Upload a workout CSV", type=["csv"])
if uploaded is None:
    sample_path = ROOT / "data" / "sample_workout_log.csv"
    if not sample_path.exists():
        st.error("No CSV uploaded and the bundled sample file is missing.")
        st.stop()
    try:
        source_frame = pd.read_csv(sample_path)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as error:
        st.error(f"The bundled sample CSV could not be read: {error}")
        st.stop()
    st.caption("Showing the bundled sample dataset. Upload a CSV to use a different log.")
else:
    source_frame, read_error = load_uploaded_csv(uploaded)
    if read_error:
        st.error(read_error)
        st.stop()

st.subheader("CSV preview")
st.dataframe(source_frame.head(20), use_container_width=True, hide_index=True)

workouts, validation_error = validate_workouts(source_frame)
if validation_error:
    st.error(validation_error)
    st.stop()

if workouts.empty:
    st.error("No valid workout rows were found.")
    st.stop()

week_table = weekly_metrics(workouts)
latest_week = workouts["week_start"].max()
selected_date = st.date_input("Choose a week (select any date in it)", value=latest_week.date())
selected_week = pd.Timestamp(selected_date) - pd.Timedelta(days=pd.Timestamp(selected_date).weekday())
previous_week = selected_week - pd.Timedelta(days=7)
current_metrics = week_table.loc[selected_week] if selected_week in week_table.index else None
previous_metrics = week_table.loc[previous_week] if previous_week in week_table.index else None
if current_metrics is None:
    current_metrics = pd.Series(
        {"rep_volume": 0, "duration_minutes": 0.0, "logged_entries": 0, "training_days": 0}
    )

data_fingerprint = hashlib.sha256(workouts[REQUIRED_COLUMNS].to_csv(index=False).encode("utf-8")).hexdigest()
analysis_key = f"v2:{MODEL}:{data_fingerprint}:{selected_week.date()}"

st.subheader(f"Week of {selected_week:%B %d, %Y}")
metric_columns = st.columns(4)
metric_columns[0].metric("Rep volume", f"{int(current_metrics['rep_volume']):,}", help="Sum of sets × reps; weight is tracked separately.")
metric_columns[1].metric("Training days", int(current_metrics["training_days"]))
metric_columns[2].metric("Workout entries", int(current_metrics["logged_entries"]))
metric_columns[3].metric("Activity time", f"{current_metrics['duration_minutes']:g} min")

if previous_metrics is None or previous_metrics["logged_entries"] == 0:
    st.caption("No logged workouts in the previous calendar week, so week-over-week change is not comparable.")
else:
    delta_volume = int(current_metrics["rep_volume"] - previous_metrics["rep_volume"])
    delta_days = int(current_metrics["training_days"] - previous_metrics["training_days"])
    st.caption(
        f"Compared with the previous calendar week: rep volume {delta_volume:+,}; "
        f"training days {delta_days:+}."
    )

summary_text = default_summary(current_metrics, previous_metrics)
st.subheader("Weekly progress summary")
saved_analysis = st.session_state.get("generated_analysis", {})
if saved_analysis.get("key") == analysis_key and saved_analysis.get("summary_is_ai"):
    st.write(saved_analysis["summary"])
else:
    st.write(summary_text)

st.subheader("Progress by exercise")
exercise_names = sorted(workouts["exercise"].unique())
selected_exercise = st.selectbox("Exercise", exercise_names)
chart_metric = st.selectbox("Chart measure", ["Rep volume (sets × reps)", "Duration (minutes)"])
if chart_metric.startswith("Rep"):
    chart_rows = workouts[workouts["reps"] > 0]
    chart_value = "rep_volume"
else:
    chart_rows = workouts[workouts["duration_min"] > 0]
    chart_value = "duration_min"
chart_rows = chart_rows[chart_rows["exercise"] == selected_exercise]
if chart_rows.empty:
    st.info(f"No {chart_metric.lower()} data is available for {selected_exercise}.")
else:
    chart_data = chart_rows.groupby("week_start")[chart_value].sum().rename(chart_metric)
    st.line_chart(chart_data, use_container_width=True)

st.subheader("Personal bests")
bests = personal_bests(workouts)
if bests.empty:
    st.info("Personal bests will appear when the log includes reps, weights, or activity duration.")
else:
    st.dataframe(bests, use_container_width=True, hide_index=True)

st.subheader("Next week's plan")
st.caption(
    "The plan uses exercises logged in the selected week. Rep volume is limited per exercise "
    "to floor(selected-week volume × 1.10); weight is not increased by this plan."
)
plan_baseline = plan_baselines(workouts, selected_week)
if not plan_baseline:
    earlier_history = workouts[workouts["date"] < selected_week + pd.Timedelta(days=7)]
    if earlier_history.empty:
        st.info("No training history is available for this first week. Log a baseline week before generating a progression plan.")
    else:
        st.info("No reps-based workouts were logged in the selected week. No progression is suggested after a missed or time-only week.")
    st.dataframe(pd.DataFrame(columns=["day", "exercise", "sets", "reps"]), use_container_width=True, hide_index=True)
else:
    st.caption("Available exercise baselines: " + ", ".join(plan_baseline.keys()))

notes = st.text_area("Optional check-in (do not include personal or confidential details)", max_chars=500)
if re.search(r"\b(pain|injur\w*|hurt|sore|ache)\b", notes, flags=re.IGNORECASE):
    st.info("Pain-related concerns are outside this app's scope. Please consult a qualified professional.")

if st.button("Generate AI summary and next-week plan", type="primary"):
    st.session_state["groq_debug_log"] = []
    ai_summary = summary_text
    summary_is_ai = False
    ai_plan = fallback_plan(plan_baseline)
    summary_issue = None
    plan_issue = None
    plan_adjusted = False
    api_key = get_api_key()
    if not api_key:
        summary_issue = "GROQ_API_KEY is not configured; showing the local summary and rule-capped plan."
    else:
        client = Groq(api_key=api_key)
        previous_for_prompt = previous_metrics
        try:
            ai_summary = ask_groq(
                client,
                "weekly_summary.txt",
                summary_payload(current_metrics, previous_for_prompt, selected_week),
                max_completion_tokens=500,
            )
            if re.search(
                r"\b(medical|diagnos\w*|treat\w*|injur\w*|supplement\w*|medication\w*|pain|therapy)\b",
                ai_summary,
                flags=re.IGNORECASE,
            ):
                ai_summary = summary_text
                summary_issue = "The AI summary did not pass the responsible-language check; showing the local summary instead."
            else:
                summary_is_ai = True
        except (APIError, ValueError, OSError) as error:
            if isinstance(error, APIError):
                record_groq_error("weekly_summary.txt", error)
            summary_issue = f"Groq could not create the summary ({error}); showing the local summary instead."

        if plan_baseline:
            plan_payload = json.dumps(
                {
                    "next_week_start": (selected_week + pd.Timedelta(days=7)).strftime("%Y-%m-%d"),
                    "exercise_baselines": [
                        {
                            "exercise": exercise,
                            "selected_week_rep_volume": values["baseline_volume"],
                            "maximum_next_week_rep_volume": values["max_next_week_volume"],
                            "typical_sets": values["typical_sets"],
                        }
                        for exercise, values in plan_baseline.items()
                    ],
                    "volume_rule": "For each exercise, total sets multiplied by reps must not exceed the provided maximum.",
                },
                ensure_ascii=True,
            )
            try:
                raw_plan = ask_groq(
                    client,
                    "next_week_plan.txt",
                    plan_payload,
                    max_completion_tokens=1200,
                )
                ai_plan, plan_adjusted = validate_and_cap_plan(raw_plan, plan_baseline)
            except (APIError, ValueError, json.JSONDecodeError, OSError) as error:
                if isinstance(error, APIError):
                    record_groq_error("next_week_plan.txt", error)
                plan_issue = f"Groq plan was unavailable or invalid ({error}); showing a local rule-capped plan instead."
                ai_plan = fallback_plan(plan_baseline)
    st.session_state["generated_analysis"] = {
        "key": analysis_key,
        "summary": ai_summary,
        "summary_is_ai": summary_is_ai,
        "plan": ai_plan,
        "summary_issue": summary_issue,
        "plan_issue": plan_issue,
        "plan_adjusted": plan_adjusted,
        "no_key": not bool(api_key),
    }
    st.rerun()

generated = st.session_state.get("generated_analysis", {})
if generated.get("key") == analysis_key:
    if generated["summary_issue"]:
        st.warning(generated["summary_issue"])
    if generated["plan_issue"]:
        st.warning(generated["plan_issue"])
    if generated["plan_adjusted"]:
        st.info("Some AI plan values were reduced so each exercise stays within the 10% volume limit.")
    plan_frame = pd.DataFrame(generated["plan"], columns=["day", "exercise", "sets", "reps"])
    st.markdown("**Plan table**")
    st.dataframe(plan_frame, use_container_width=True, hide_index=True)
    st.markdown("**Plan JSON**")
    st.code(json.dumps(generated["plan"], indent=2), language="json")
elif plan_baseline:
    local_plan = fallback_plan(plan_baseline)
    st.markdown("**Rule-capped plan preview**")
    st.dataframe(
        pd.DataFrame(local_plan, columns=["day", "exercise", "sets", "reps"]),
        use_container_width=True,
        hide_index=True,
    )
    st.code(json.dumps(local_plan, indent=2), language="json")

st.subheader("Recent weekly metrics")
st.dataframe(week_table.tail(12).reset_index(), use_container_width=True, hide_index=True)

st.divider()
st.caption(f"Groq model: {MODEL}. Counts and progress metrics are computed locally with pandas.")
with st.expander("Groq response debug", expanded=False):
    st.caption(
        "Shows provider response metadata and returned text, not your API key or prompt. "
        "Review it before sharing a screenshot."
    )
    debug_entries = st.session_state.get("groq_debug_log", [])
    if debug_entries:
        st.json(debug_entries)
    else:
        st.info("Click 'Generate AI summary and next-week plan' to capture a Groq response.")
