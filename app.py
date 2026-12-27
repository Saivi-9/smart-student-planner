import os
from datetime import datetime, timedelta, timezone

try:
    from flask import Flask, render_template, redirect, url_for, request, flash, jsonify
    from flask_login import LoginManager, current_user, login_user, login_required, logout_user
    from werkzeug.security import check_password_hash, generate_password_hash
    from config import Config
    from models import db, User, Task, Grade
except ImportError:  # pragma: no cover - allow pure GPA & date utility imports in lightweight test runners
    Flask = None



def parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def calculate_gpa(entries):
    if not entries:
        return 0.0

    total_credits = sum(entry.credits for entry in entries)
    if total_credits <= 0:
        return 0.0

    total_points = sum(GRADE_POINTS.get(entry.grade, 0.0) * entry.credits for entry in entries)
    return round(total_points / total_credits, 2)


def get_academic_standing(gpa, courses_count):
    if courses_count <= 0:
        return "No Grades Recorded"
    if gpa >= 3.7:
        return "Dean's List"
    if gpa >= 2.0:
        return "Good Standing"
    return "Academic Warning"


def calculate_target_gpa_credits(entries, target_gpa, future_grade="A"):
    """Calculate additional credits at future_grade required to achieve target_gpa."""
    future_points = GRADE_POINTS.get(future_grade.upper(), 4.0)
    total_credits = sum(entry.credits for entry in entries if entry.credits > 0)
    total_points = sum(GRADE_POINTS.get(entry.grade, 0.0) * entry.credits for entry in entries if entry.credits > 0)

    current_gpa = (total_points / total_credits) if total_credits > 0 else 0.0
    if total_credits > 0 and current_gpa >= target_gpa:
        return 0.0
    if total_credits == 0:
        return 0.0 if target_gpa <= future_points else None
    if target_gpa >= future_points:
        return None

    needed = (target_gpa * total_credits - total_points) / (future_points - target_gpa)
    return round(max(0.0, needed), 2)


def summarize_task_workload(tasks, today=None):
    """Compute priority breakdown, completion rate, and deadline urgency counts across tasks."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    by_priority = {"High": 0, "Medium": 0, "Low": 0}
    completed = 0
    overdue = 0
    due_today = 0
    high_priority_pending = 0

    for t in tasks:
        status_low = (getattr(t, "status", "") or "").lower()
        prio = (getattr(t, "priority", "Medium") or "Medium").capitalize()
        if prio not in by_priority:
            by_priority[prio] = 0
        by_priority[prio] += 1

        if status_low == "completed":
            completed += 1
        else:
            if prio == "High":
                high_priority_pending += 1
            due = getattr(t, "due_date", None)
            if due:
                if due < today:
                    overdue += 1
                elif due == today:
                    due_today += 1

    total = len(tasks)
    completion_rate = round((completed / total) * 100.0, 1) if total > 0 else 0.0
    return {
        "total_tasks": total,
        "completed_tasks": completed,
        "pending_tasks": total - completed,
        "completion_rate_pct": completion_rate,
        "overdue_tasks": overdue,
        "due_today_tasks": due_today,
        "high_priority_pending": high_priority_pending,
        "priority_breakdown": by_priority,
    }



def summarize_task_priorities(tasks):
    """Aggregate pending and completed task counts by priority tier and compute completion percentage."""
    tiers = ("High", "Medium", "Low")
    breakdown = {tier: {"total": 0, "pending": 0, "completed": 0} for tier in tiers}
    total_completed = 0

    for task in tasks:
        raw_priority = (getattr(task, "priority", None) or "Medium").strip().capitalize()
        tier = raw_priority if raw_priority in breakdown else "Medium"
        is_done = (getattr(task, "status", "") or "").strip().lower() == "completed"
        breakdown[tier]["total"] += 1
        if is_done:
            breakdown[tier]["completed"] += 1
            total_completed += 1
        else:
            breakdown[tier]["pending"] += 1

    total = len(tasks)
    completion_rate = round((total_completed / total) * 100.0, 1) if total > 0 else 0.0
    return {
        "total_tasks": total,
        "completed_tasks": total_completed,
        "pending_tasks": total - total_completed,
        "completion_rate_pct": completion_rate,
        "by_priority": breakdown,
    }


def summarize_grade_distribution(entries):
    """Aggregate letter-grade frequency, credit tiers (honors/satisfactory/at-risk), and GPA metrics."""
    by_letter = {}
    honors_credits = 0.0
    satisfactory_credits = 0.0
    at_risk_credits = 0.0
    total_credits = 0.0

    for entry in entries:
        letter = (getattr(entry, "grade", "") or "").strip().upper()
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        if credits <= 0 or letter not in GRADE_POINTS:
            continue
        pts = GRADE_POINTS[letter]
        by_letter[letter] = by_letter.get(letter, 0) + 1
        total_credits += credits
        if pts >= 3.7:
            honors_credits += credits
        elif pts >= 2.0:
            satisfactory_credits += credits
        else:
            at_risk_credits += credits

    gpa_val = calculate_gpa(entries)
    return {
        "courses_count": len(entries),
        "total_credits": round(total_credits, 2),
        "gpa": gpa_val,
        "academic_standing": get_academic_standing(gpa_val, len(entries)),
        "honors_credits": round(honors_credits, 2),
        "satisfactory_credits": round(satisfactory_credits, 2),
        "at_risk_credits": round(at_risk_credits, 2),
        "letter_counts": by_letter,
    }


def get_overdue_tasks_summary(tasks, today=None):
    """Collect and rank incomplete overdue tasks by days overdue and priority urgency."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    overdue_items = []
    high_priority_overdue = 0

    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() == "completed":
            continue
        due = getattr(t, "due_date", None)
        if not due or due >= today:
            continue

        days_overdue = (today - due).days
        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        if priority_str == "High":
            high_priority_overdue += 1

        overdue_items.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "due_date": due.isoformat(),
            "days_overdue": days_overdue,
            "priority": priority_str,
            "status": status_str,
        })

    overdue_items.sort(key=lambda item: (-item["days_overdue"], item["title"]))
    max_overdue = overdue_items[0]["days_overdue"] if overdue_items else 0
    return {
        "overdue_count": len(overdue_items),
        "high_priority_overdue_count": high_priority_overdue,
        "max_days_overdue": max_overdue,
        "tasks": overdue_items,
    }


def get_due_today_tasks_summary(tasks, today=None):
    """Collect incomplete tasks due today and rank them by priority urgency."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    due_today_items = []
    high_priority_due_today = 0

    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() == "completed":
            continue
        due = getattr(t, "due_date", None)
        if not due or due != today:
            continue

        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        if priority_str == "High":
            high_priority_due_today += 1

        due_today_items.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "due_date": due.isoformat(),
            "priority": priority_str,
            "status": status_str,
        })

    due_today_items.sort(key=lambda item: (priority_rank.get(item["priority"], 1), item["title"]))
    return {
        "date": today.isoformat(),
        "due_today_count": len(due_today_items),
        "high_priority_due_today_count": high_priority_due_today,
        "tasks": due_today_items,
    }


def get_completed_tasks_summary(tasks):
    """Collect completed tasks, rank by priority tier, and compute overall completion rate."""
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    completed_items = []
    high_priority_completed = 0

    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() != "completed":
            continue

        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        if priority_str == "High":
            high_priority_completed += 1

        due = getattr(t, "due_date", None)
        completed_items.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "due_date": due.isoformat() if due else "",
            "priority": priority_str,
            "status": status_str,
        })

    completed_items.sort(key=lambda item: (priority_rank.get(item["priority"], 1), item["title"]))
    total_count = len(tasks)
    completion_pct = round((len(completed_items) / total_count) * 100.0, 1) if total_count > 0 else 0.0
    return {
        "total_tasks": total_count,
        "completed_count": len(completed_items),
        "high_priority_completed_count": high_priority_completed,
        "completion_rate_pct": completion_pct,
        "tasks": completed_items,
    }


def get_high_priority_focus_queue(tasks, today=None):
    """Return incomplete High-priority tasks ordered by earliest due date with days-remaining telemetry."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    focus_items = []
    overdue_high = 0
    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() == "completed":
            continue
        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        if priority_str != "High":
            continue

        due = getattr(t, "due_date", None)
        days_until_due = (due - today).days if due else None
        if days_until_due is not None and days_until_due < 0:
            overdue_high += 1

        focus_items.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "due_date": due.isoformat() if due else "",
            "days_until_due": days_until_due,
            "priority": "High",
            "status": status_str,
        })

    focus_items.sort(key=lambda item: (item["days_until_due"] is None, item["days_until_due"] if item["days_until_due"] is not None else 999999, item["title"]))
    return {
        "high_priority_pending_count": len(focus_items),
        "overdue_high_priority_count": overdue_high,
        "next_urgent_task": focus_items[0]["title"] if focus_items else None,
        "tasks": focus_items,
    }


def get_in_progress_tasks_summary(tasks, today=None):
    """Collect active 'In progress' tasks ordered by priority tier and due date with overdue counts."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    active_items = []
    high_priority_active = 0
    overdue_active = 0

    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() != "in progress":
            continue

        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        if priority_str == "High":
            high_priority_active += 1

        due = getattr(t, "due_date", None)
        if due and due < today:
            overdue_active += 1

        active_items.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "due_date": due.isoformat() if due else "",
            "priority": priority_str,
            "status": status_str,
        })

    active_items.sort(key=lambda item: (priority_rank.get(item["priority"], 1), item["due_date"] == "", item["due_date"], item["title"]))
    return {
        "in_progress_count": len(active_items),
        "high_priority_in_progress_count": high_priority_active,
        "overdue_in_progress_count": overdue_active,
        "tasks": active_items,
    }


def get_upcoming_deadline_risk_summary(tasks, window_days=7, today=None):
    """Collect incomplete tasks due within window_days, stratified by urgency level."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    safe_window = max(1, min(90, int(window_days)))
    horizon = today + timedelta(days=safe_window)
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    items = []
    immediate_count = 0
    high_priority_count = 0

    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() == "completed":
            continue
        due = getattr(t, "due_date", None)
        if not due or due < today or due > horizon:
            continue

        days_left = (due - today).days
        if days_left <= 1:
            urgency = "IMMEDIATE"
            immediate_count += 1
        elif days_left <= 3:
            urgency = "SOON"
        else:
            urgency = "UPCOMING"

        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        if priority_str == "High":
            high_priority_count += 1

        items.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "due_date": due.isoformat(),
            "days_until_due": days_left,
            "urgency_level": urgency,
            "priority": priority_str,
            "status": status_str,
        })

    items.sort(key=lambda item: (item["days_until_due"], priority_rank.get(item["priority"], 1), item["title"]))
    return {
        "window_days": safe_window,
        "upcoming_count": len(items),
        "immediate_due_count": immediate_count,
        "high_priority_upcoming_count": high_priority_count,
        "tasks": items,
    }


def get_weekly_study_load_forecast(tasks, today=None):
    """Forecast 7-day incomplete task volume and weighted effort points, identifying peak workload days."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    end_date = today + timedelta(days=6)
    effort_weights = {"High": 3, "Medium": 2, "Low": 1}

    buckets = {}
    for offset in range(7):
        day_obj = today + timedelta(days=offset)
        buckets[day_obj] = {
            "date": day_obj.isoformat(),
            "day_name": day_obj.strftime("%A"),
            "task_count": 0,
            "high_priority_count": 0,
            "effort_points": 0,
            "task_titles": [],
        }

    overdue_carryover = 0
    unscheduled_pending = 0
    scheduled_count = 0
    total_effort = 0

    for t in tasks:
        status_str = (getattr(t, "status", "") or "").strip()
        if status_str.lower() == "completed":
            continue

        due = getattr(t, "due_date", None)
        if due is None:
            unscheduled_pending += 1
            continue
        if due < today:
            overdue_carryover += 1
            continue
        if due > end_date:
            continue

        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        pts = effort_weights.get(priority_str, 2)
        day_entry = buckets[due]
        day_entry["task_count"] += 1
        if priority_str == "High":
            day_entry["high_priority_count"] += 1
        day_entry["effort_points"] += pts
        day_entry["task_titles"].append(getattr(t, "title", ""))

        scheduled_count += 1
        total_effort += pts

    daily_breakdown = [buckets[today + timedelta(days=offset)] for offset in range(7)]
    peak_day = max(daily_breakdown, key=lambda d: (d["effort_points"], d["task_count"]), default=None)
    peak_count = max((d["task_count"] for d in daily_breakdown), default=0)
    peak_date = peak_day["date"] if (peak_day and peak_day["task_count"] > 0) else None

    if total_effort >= 12 or peak_count >= 3:
        workload_status = "HEAVY"
    elif total_effort >= 5 or peak_count >= 2:
        workload_status = "MODERATE"
    else:
        workload_status = "LIGHT"

    return {
        "start_date": today.isoformat(),
        "end_date": end_date.isoformat(),
        "scheduled_7d_count": scheduled_count,
        "overdue_carryover_count": overdue_carryover,
        "unscheduled_pending_count": unscheduled_pending,
        "total_7d_effort_points": total_effort,
        "peak_load_date": peak_date,
        "peak_load_count": peak_count,
        "workload_status": workload_status,
        "daily_breakdown": daily_breakdown,
    }


def get_course_gpa_impact_summary(grades):
    """Summarize per-course credit share, weighted quality points, and projected GPA with an extra 3-credit A."""
    if not grades:
        return {
            "courses_count": 0,
            "total_credits": 0.0,
            "cumulative_gpa": 0.0,
            "projected_gpa_with_next_a": 4.0,
            "strongest_course": None,
            "weakest_course": None,
            "courses": [],
        }

    total_credits = 0.0
    total_quality_points = 0.0
    enriched = []
    for g in grades:
        credits = float(getattr(g, "credits", 0.0) or 0.0)
        grade_letter = (getattr(g, "grade", "F") or "F").strip().upper()
        pts = GRADE_POINTS.get(grade_letter, 0.0)
        q_pts = credits * pts
        total_credits += credits
        total_quality_points += q_pts
        enriched.append({
            "course": getattr(g, "course", ""),
            "credits": round(credits, 2),
            "grade": grade_letter,
            "grade_points": pts,
            "quality_points": round(q_pts, 2),
        })

    cumulative_gpa = round(total_quality_points / total_credits, 2) if total_credits > 0 else 0.0
    projected_next_a = round((total_quality_points + 12.0) / (total_credits + 3.0), 2) if total_credits >= 0 else 4.0

    for item in enriched:
        item["credit_share_pct"] = round((item["credits"] / total_credits) * 100.0, 1) if total_credits > 0 else 0.0

    enriched.sort(key=lambda item: (-item["grade_points"], -item["credits"], item["course"]))
    strongest = enriched[0]["course"]
    weakest = min(enriched, key=lambda item: (item["grade_points"], -item["credits"], item["course"]))["course"]

    return {
        "courses_count": len(enriched),
        "total_credits": round(total_credits, 2),
        "cumulative_gpa": cumulative_gpa,
        "projected_gpa_with_next_a": projected_next_a,
        "strongest_course": strongest,
        "weakest_course": weakest,
        "courses": enriched,
    }


def get_unscheduled_tasks_summary(tasks):
    """Summarize pending tasks that have no due_date assigned so backlog items are not overlooked."""
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    priority_breakdown = {"High": 0, "Medium": 0, "Low": 0}
    unscheduled = []
    high_priority_count = 0
    in_progress_count = 0

    for t in tasks:
        status = (getattr(t, "status", "Not started") or "Not started").strip()
        if status.lower() == "completed" or getattr(t, "due_date", None) is not None:
            continue

        priority = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        priority_breakdown[priority] = priority_breakdown.get(priority, 0) + 1
        if priority == "High":
            high_priority_count += 1
        if status.lower() == "in progress":
            in_progress_count += 1

        unscheduled.append({
            "id": getattr(t, "id", None),
            "title": getattr(t, "title", ""),
            "priority": priority,
            "status": status,
        })

    unscheduled.sort(key=lambda item: (priority_rank.get(item["priority"], 3), item["title"].lower()))
    return {
        "unscheduled_count": len(unscheduled),
        "high_priority_unscheduled_count": high_priority_count,
        "in_progress_unscheduled_count": in_progress_count,
        "priority_breakdown": priority_breakdown,
        "tasks": unscheduled,
    }


def get_task_completion_analytics(tasks, today=None):
    """Compute overall and high-priority completion rates, status counts, and schedule momentum."""
    if today is None:
        today = datetime.now(timezone.utc).date()

    total = len(tasks)
    status_counts = {"Completed": 0, "In progress": 0, "Not started": 0}
    completed_count = 0
    overdue_incomplete = 0
    on_time_or_upcoming = 0
    high_total = 0
    high_completed = 0

    for t in tasks:
        raw_status = (getattr(t, "status", "Not started") or "Not started").strip()
        lower_status = raw_status.lower()
        priority_str = (getattr(t, "priority", "Medium") or "Medium").strip().capitalize()
        due = getattr(t, "due_date", None)

        if priority_str == "High":
            high_total += 1

        if lower_status == "completed":
            completed_count += 1
            status_counts["Completed"] += 1
            if priority_str == "High":
                high_completed += 1
        else:
            if lower_status == "in progress":
                status_counts["In progress"] += 1
            else:
                status_counts["Not started"] += 1
            if due and due < today:
                overdue_incomplete += 1
            else:
                on_time_or_upcoming += 1

    completion_rate = round((completed_count / total) * 100.0, 1) if total > 0 else 100.0
    high_completion_rate = round((high_completed / high_total) * 100.0, 1) if high_total > 0 else 100.0

    if overdue_incomplete == 0 and completion_rate >= 50.0:
        momentum = "ON_TRACK"
    elif overdue_incomplete <= 1:
        momentum = "NEEDS_ATTENTION"
    else:
        momentum = "BEHIND_SCHEDULE"

    return {
        "total_tasks": total,
        "completed_count": completed_count,
        "completion_rate_pct": completion_rate,
        "high_priority_completion_rate_pct": high_completion_rate,
        "on_time_or_upcoming_count": on_time_or_upcoming,
        "overdue_incomplete_count": overdue_incomplete,
        "status_counts": status_counts,
        "momentum_status": momentum,
    }


def simulate_term_gpa_impact(grades, additional_credits=3.0, expected_grade="A"):
    """Project cumulative GPA and standing after adding a hypothetical course grade."""
    safe_credits = max(0.5, min(30.0, float(additional_credits)))
    grade_key = (expected_grade or "A").strip().upper()
    if grade_key not in GRADE_POINTS:
        grade_key = "A"

    current_credits = round(sum(float(getattr(g, "credits", 0.0) or 0.0) for g in grades), 2)
    current_quality_points = sum(
        float(getattr(g, "credits", 0.0) or 0.0)
        * GRADE_POINTS.get((getattr(g, "grade", "F") or "F").strip().upper(), 0.0)
        for g in grades
    )
    current_gpa = round(current_quality_points / current_credits, 2) if current_credits > 0 else 0.0

    added_points = safe_credits * GRADE_POINTS[grade_key]
    projected_credits = round(current_credits + safe_credits, 2)
    projected_gpa = round((current_quality_points + added_points) / projected_credits, 2)
    gpa_delta = round(projected_gpa - current_gpa, 2)

    return {
        "current_gpa": current_gpa,
        "current_credits": current_credits,
        "additional_credits": round(safe_credits, 2),
        "expected_grade": grade_key,
        "projected_gpa": projected_gpa,
        "gpa_delta": gpa_delta,
        "projected_standing": get_academic_standing(projected_gpa, len(grades) + 1),
    }


def get_grade_point_recovery_plan(grades, target_gpa=3.5):
    """Identify courses currently pulling GPA below target_gpa and compute the exact GPA gap."""
    safe_target = max(0.0, min(4.0, float(target_gpa)))
    current_gpa = calculate_gpa(grades)
    total_credits = round(sum(float(getattr(g, "credits", 0.0) or 0.0) for g in grades), 2)
    gpa_gap = round(max(0.0, safe_target - current_gpa), 2)

    below_target = []
    for g in grades:
        letter = (getattr(g, "grade", "F") or "F").strip().upper()
        pts = GRADE_POINTS.get(letter, 0.0)
        if pts < safe_target:
            below_target.append({
                "course": getattr(g, "course", ""),
                "credits": round(float(getattr(g, "credits", 0.0) or 0.0), 2),
                "grade": letter,
                "grade_points": pts,
                "points_below_target": round(safe_target - pts, 2),
            })

    below_target.sort(key=lambda item: (item["grade_points"], -item["credits"], item["course"]))
    return {
        "target_gpa": round(safe_target, 2),
        "current_gpa": current_gpa,
        "total_credits": total_credits,
        "gpa_gap_to_target": gpa_gap,
        "at_or_above_target": current_gpa >= safe_target if total_credits > 0 else False,
        "below_target_courses_count": len(below_target),
        "below_target_courses": below_target,
    }


def get_academic_readiness_scorecard(tasks, grades, today=None):
    """Combine task execution momentum and GPA health into a unified 0-100 readiness scorecard."""
    task_analytics = get_task_completion_analytics(tasks, today=today)
    current_gpa = calculate_gpa(grades)
    standing = get_academic_standing(current_gpa, len(grades))

    at_risk_courses_count = 0
    for g in grades:
        letter = (getattr(g, "grade", "F") or "F").strip().upper()
        if GRADE_POINTS.get(letter, 0.0) < 2.0:
            at_risk_courses_count += 1

    gpa_component = (current_gpa / 4.0) * 50.0 if grades else 25.0
    task_component = (task_analytics["completion_rate_pct"] / 100.0) * 50.0
    overdue_penalty = min(25.0, task_analytics["overdue_incomplete_count"] * 10.0)
    readiness_score = round(max(0.0, min(100.0, gpa_component + task_component - overdue_penalty)), 1)

    if readiness_score >= 80.0 and task_analytics["overdue_incomplete_count"] == 0:
        tier = "THRIVING"
    elif readiness_score >= 55.0:
        tier = "STEADY"
    else:
        tier = "AT_RISK"

    risk_flags = []
    if task_analytics["overdue_incomplete_count"] > 0:
        risk_flags.append("OVERDUE_TASKS")
    if task_analytics["high_priority_completion_rate_pct"] < 50.0:
        risk_flags.append("LOW_HIGH_PRIORITY_COMPLETION")
    if at_risk_courses_count > 0:
        risk_flags.append("AT_RISK_GRADES")
    if not grades:
        risk_flags.append("NO_GRADES_RECORDED")

    return {
        "readiness_score": readiness_score,
        "readiness_tier": tier,
        "current_gpa": current_gpa,
        "academic_standing": standing,
        "at_risk_courses_count": at_risk_courses_count,
        "total_tasks": task_analytics["total_tasks"],
        "completion_rate_pct": task_analytics["completion_rate_pct"],
        "overdue_incomplete_count": task_analytics["overdue_incomplete_count"],
        "momentum_status": task_analytics["momentum_status"],
        "risk_flags": risk_flags,
    }


def get_daily_study_allocation_plan(tasks, available_hours=4.0, today=None):
    """Allocate a daily study hour budget across incomplete tasks by urgency and priority."""
    budget = round(max(0.5, min(16.0, float(available_hours))), 2)
    ref_day = today or datetime.now(timezone.utc).date()

    priority_weights = {"high": 3.0, "medium": 2.0, "low": 1.0}
    candidates = []
    has_overdue_high = False

    for task in tasks:
        status = (getattr(task, "status", "Not started") or "Not started").strip()
        if status.lower() == "completed":
            continue

        priority_raw = (getattr(task, "priority", "Medium") or "Medium").strip()
        priority_weight = priority_weights.get(priority_raw.lower(), 1.0)
        due = getattr(task, "due_date", None)

        if due is None:
            urgency_bucket = "UNSCHEDULED"
            urgency_mult = 1.0
        elif due < ref_day:
            urgency_bucket = "OVERDUE"
            urgency_mult = 3.0
            if priority_raw.lower() == "high":
                has_overdue_high = True
        elif due == ref_day:
            urgency_bucket = "DUE_TODAY"
            urgency_mult = 2.5
        elif due <= ref_day + timedelta(days=3):
            urgency_bucket = "DUE_SOON"
            urgency_mult = 2.0
        elif due <= ref_day + timedelta(days=7):
            urgency_bucket = "THIS_WEEK"
            urgency_mult = 1.5
        else:
            urgency_bucket = "UPCOMING"
            urgency_mult = 1.0

        weight = round(priority_weight * urgency_mult, 2)
        candidates.append({
            "title": getattr(task, "title", "Untitled"),
            "priority": priority_raw,
            "status": status,
            "due_date": due.isoformat() if due else None,
            "_due_sort": due.isoformat() if due else "9999-12-31",
            "urgency_bucket": urgency_bucket,
            "weight": weight,
        })

    if not candidates:
        return {
            "available_hours": budget,
            "active_tasks_count": 0,
            "allocated_hours_total": 0.0,
            "unallocated_hours": budget,
            "overload_warning": False,
            "allocations": [],
        }

    total_weight = sum(item["weight"] for item in candidates)
    allocations = []
    for item in candidates:
        share = item["weight"] / total_weight
        allocated = round(budget * share, 2)
        allocations.append({
            "title": item["title"],
            "priority": item["priority"],
            "status": item["status"],
            "due_date": item["due_date"],
            "urgency_bucket": item["urgency_bucket"],
            "weight": item["weight"],
            "allocated_hours": allocated,
            "share_pct": round(share * 100.0, 1),
            "_due_sort": item["_due_sort"],
        })

    allocations.sort(key=lambda x: (-x["allocated_hours"], x["_due_sort"], x["title"]))
    for entry in allocations:
        del entry["_due_sort"]

    allocated_total = round(sum(entry["allocated_hours"] for entry in allocations), 2)
    unallocated = round(max(0.0, budget - allocated_total), 2)
    avg_hours_per_task = budget / len(allocations)
    overload_warning = has_overdue_high or avg_hours_per_task < 0.5

    return {
        "available_hours": budget,
        "active_tasks_count": len(allocations),
        "allocated_hours_total": allocated_total,
        "unallocated_hours": unallocated,
        "overload_warning": overload_warning,
        "allocations": allocations,
    }


def get_deadline_congestion_report(tasks, max_per_day=2, window_days=14, today=None):
    """Detect upcoming calendar days overloaded with too many incomplete task deadlines."""
    limit = max(1, min(10, int(max_per_day)))
    window = max(1, min(60, int(window_days)))
    ref_day = today or datetime.now(timezone.utc).date()
    end_day = ref_day + timedelta(days=window)

    grouped = {}
    for task in tasks:
        status = (getattr(task, "status", "Not started") or "Not started").strip()
        if status.lower() == "completed":
            continue
        due = getattr(task, "due_date", None)
        if due is None or due < ref_day or due > end_day:
            continue
        key = due.isoformat()
        grouped.setdefault(key, []).append(task)

    congested_dates = []
    peak_day = None
    peak_task_count = 0
    total_scheduled = 0

    for due_str in sorted(grouped.keys()):
        day_tasks = grouped[due_str]
        count = len(day_tasks)
        total_scheduled += count
        if count > peak_task_count:
            peak_task_count = count
            peak_day = due_str

        if count > limit:
            high_count = sum(
                1
                for t in day_tasks
                if (getattr(t, "priority", "Medium") or "Medium").strip().lower() == "high"
            )
            congested_dates.append({
                "due_date": due_str,
                "task_count": count,
                "excess_tasks": count - limit,
                "high_priority_count": high_count,
                "tasks": sorted(getattr(t, "title", "Untitled") for t in day_tasks),
            })

    if not congested_dates:
        congestion_level = "NONE"
    elif len(congested_dates) >= 2 or any(
        d["excess_tasks"] >= 2 or d["high_priority_count"] >= 2 for d in congested_dates
    ):
        congestion_level = "HIGH"
    else:
        congestion_level = "MODERATE"

    return {
        "window_days": window,
        "max_per_day": limit,
        "total_scheduled_in_window": total_scheduled,
        "unique_due_dates": len(grouped),
        "congested_days_count": len(congested_dates),
        "peak_day": peak_day,
        "peak_task_count": peak_task_count,
        "congestion_level": congestion_level,
        "congested_dates": congested_dates,
    }


def get_gpa_safety_buffer_report(grades, min_target_gpa=3.0, next_course_credits=3.0):
    """Analyze GPA cushion above a target threshold and minimum grade needed in the next course."""
    target = round(max(0.0, min(4.0, float(min_target_gpa))), 2)
    next_credits = round(max(0.5, min(12.0, float(next_course_credits))), 2)
    ordered_letters = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A"]

    total_credits = 0.0
    total_qp = 0.0
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        total_credits += credits
        total_qp += credits * GRADE_POINTS[grade_key]

    if total_credits == 0.0:
        min_letter = next(
            (g for g in ordered_letters if GRADE_POINTS[g] >= target - 1e-9),
            None,
        )
        return {
            "current_gpa": 0.0,
            "total_credits": 0.0,
            "min_target_gpa": target,
            "gpa_margin": round(-target, 2),
            "next_course_credits": next_credits,
            "min_next_grade_points": target,
            "min_next_letter_grade": min_letter,
            "buffer_status": "NO_GRADES",
        }

    current_gpa = round(total_qp / total_credits, 2)
    gpa_margin = round(current_gpa - target, 2)
    needed_qp = target * (total_credits + next_credits) - total_qp
    raw_min_gp = needed_qp / next_credits
    min_next_gp = round(max(0.0, raw_min_gp), 2)
    min_letter = next(
        (g for g in ordered_letters if GRADE_POINTS[g] >= min_next_gp - 1e-9),
        None,
    )

    if min_next_gp > 4.0:
        buffer_status = "CRITICAL"
    elif current_gpa < target:
        buffer_status = "AT_RISK"
    elif min_next_gp > 3.0:
        buffer_status = "TIGHT"
    else:
        buffer_status = "COMFORTABLE"

    return {
        "current_gpa": current_gpa,
        "total_credits": round(total_credits, 2),
        "min_target_gpa": target,
        "gpa_margin": gpa_margin,
        "next_course_credits": next_credits,
        "min_next_grade_points": min_next_gp,
        "min_next_letter_grade": min_letter,
        "buffer_status": buffer_status,
    }


def get_honors_eligibility_tracker(grades, honors_gpa=3.7, min_credits=12.0):
    """Evaluate Dean's List / academic honors eligibility against GPA and minimum credit thresholds."""
    target_gpa = round(max(2.0, min(4.0, float(honors_gpa))), 2)
    req_credits = round(max(1.0, min(120.0, float(min_credits))), 2)

    total_credits = 0.0
    total_qp = 0.0
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        total_credits += credits
        total_qp += credits * GRADE_POINTS[grade_key]

    if total_credits == 0.0:
        return {
            "current_gpa": 0.0,
            "completed_credits": 0.0,
            "honors_gpa_threshold": target_gpa,
            "min_credits_required": req_credits,
            "gpa_gap": round(-target_gpa, 2),
            "credits_remaining": req_credits,
            "credits_of_a_needed": None,
            "eligible_now": False,
            "eligibility_status": "NO_GRADES",
        }

    current_gpa = round(total_qp / total_credits, 2)
    completed_credits = round(total_credits, 2)
    gpa_gap = round(current_gpa - target_gpa, 2)
    credits_remaining = round(max(0.0, req_credits - total_credits), 2)

    if current_gpa >= target_gpa:
        credits_of_a_needed = 0.0
    elif target_gpa >= 4.0:
        credits_of_a_needed = None
    else:
        credits_of_a_needed = round(
            max(0.0, (target_gpa * total_credits - total_qp) / (4.0 - target_gpa)),
            2,
        )

    meets_gpa = current_gpa >= target_gpa
    meets_credits = total_credits >= req_credits
    eligible_now = meets_gpa and meets_credits

    if eligible_now:
        status = "HONORS_ELIGIBLE"
    elif meets_gpa:
        status = "NEEDS_MORE_CREDITS"
    elif meets_credits:
        status = "BELOW_GPA_THRESHOLD"
    else:
        status = "NEEDS_CREDITS_AND_GPA"

    return {
        "current_gpa": current_gpa,
        "completed_credits": completed_credits,
        "honors_gpa_threshold": target_gpa,
        "min_credits_required": req_credits,
        "gpa_gap": gpa_gap,
        "credits_remaining": credits_remaining,
        "credits_of_a_needed": credits_of_a_needed,
        "eligible_now": eligible_now,
        "eligibility_status": status,
    }


def get_credit_load_audit(grades, min_fulltime_credits=12.0, recommended_max_credits=18.0):
    """Audit enrolled/completed credit load balance, course weight share, and overload risk."""
    min_ft = round(max(1.0, min(30.0, float(min_fulltime_credits))), 2)
    rec_max = round(max(min_ft, min(36.0, float(recommended_max_credits))), 2)

    valid_courses = []
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        valid_courses.append({
            "course": getattr(entry, "course", "") or "Course",
            "credits": round(credits, 2),
            "grade": grade_key,
            "grade_points": GRADE_POINTS[grade_key],
        })

    if not valid_courses:
        return {
            "total_credits": 0.0,
            "course_count": 0,
            "average_course_credits": 0.0,
            "min_fulltime_credits": min_ft,
            "recommended_max_credits": rec_max,
            "load_status": "NO_COURSES",
            "overload_credits": 0.0,
            "credits_to_fulltime": min_ft,
            "heaviest_course": None,
        }

    total_credits = round(sum(c["credits"] for c in valid_courses), 2)
    course_count = len(valid_courses)
    avg_credits = round(total_credits / course_count, 2)
    heaviest = max(valid_courses, key=lambda c: (c["credits"], -c["grade_points"]))
    heaviest_payload = {
        **heaviest,
        "credit_share_pct": round((heaviest["credits"] / total_credits) * 100.0, 1),
    }

    if total_credits < min_ft:
        load_status = "PART_TIME"
    elif total_credits <= rec_max:
        load_status = "BALANCED_FULL_TIME"
    else:
        load_status = "OVERLOADED"

    return {
        "total_credits": total_credits,
        "course_count": course_count,
        "average_course_credits": avg_credits,
        "min_fulltime_credits": min_ft,
        "recommended_max_credits": rec_max,
        "load_status": load_status,
        "overload_credits": round(max(0.0, total_credits - rec_max), 2),
        "credits_to_fulltime": round(max(0.0, min_ft - total_credits), 2),
        "heaviest_course": heaviest_payload,
    }


def get_term_gpa_projection_summary(
    grades,
    remaining_credits=6.0,
    optimistic_grade="A",
    conservative_grade="B",
):
    """Project end-of-term cumulative GPA across optimistic, midpoint, and conservative scenarios."""
    rem_credits = round(max(0.5, min(30.0, float(remaining_credits))), 2)
    opt_key = (optimistic_grade or "A").strip().upper()
    if opt_key not in GRADE_POINTS:
        opt_key = "A"
    cons_key = (conservative_grade or "B").strip().upper()
    if cons_key not in GRADE_POINTS:
        cons_key = "B"

    opt_gp = GRADE_POINTS[opt_key]
    cons_gp = GRADE_POINTS[cons_key]
    if cons_gp > opt_gp:
        opt_key, cons_key = cons_key, opt_key
        opt_gp, cons_gp = cons_gp, opt_gp

    completed_credits = 0.0
    total_qp = 0.0
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        completed_credits += credits
        total_qp += credits * GRADE_POINTS[grade_key]

    current_gpa = round(total_qp / completed_credits, 2) if completed_credits > 0.0 else 0.0
    total_projected_credits = round(completed_credits + rem_credits, 2)
    optimistic_gpa = round((total_qp + rem_credits * opt_gp) / total_projected_credits, 2)
    conservative_gpa = round((total_qp + rem_credits * cons_gp) / total_projected_credits, 2)
    midpoint_gpa = round((optimistic_gpa + conservative_gpa) / 2.0, 2)

    return {
        "current_gpa": current_gpa,
        "completed_credits": round(completed_credits, 2),
        "remaining_credits": rem_credits,
        "projected_total_credits": total_projected_credits,
        "optimistic_grade": opt_key,
        "conservative_grade": cons_key,
        "optimistic_gpa": optimistic_gpa,
        "midpoint_gpa": midpoint_gpa,
        "conservative_gpa": conservative_gpa,
        "gpa_spread": round(optimistic_gpa - conservative_gpa, 2),
        "honors_reachable": optimistic_gpa >= 3.7,
    }


def get_course_grade_stability_summary(grades, target_gpa=3.5):
    """Evaluate grade-point spread, standard deviation, anchor courses, and at-risk courses."""
    target = round(max(0.0, min(4.0, float(target_gpa))), 2)

    valid_courses = []
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        valid_courses.append({
            "course": getattr(entry, "course", "") or "Course",
            "credits": round(credits, 2),
            "grade": grade_key,
            "grade_points": GRADE_POINTS[grade_key],
        })

    if not valid_courses:
        return {
            "course_count": 0,
            "credit_weighted_gpa": 0.0,
            "target_gpa": target,
            "meets_target_gpa": False,
            "gpa_std_dev": 0.0,
            "grade_point_range": 0.0,
            "stability_tier": "NO_COURSES",
            "anchor_courses": [],
            "at_risk_courses": [],
        }

    total_credits = sum(c["credits"] for c in valid_courses)
    weighted_gpa = round(
        sum(c["credits"] * c["grade_points"] for c in valid_courses) / total_credits,
        2,
    )
    points = [c["grade_points"] for c in valid_courses]
    mean_gp = sum(points) / len(points)
    variance = sum((gp - mean_gp) ** 2 for gp in points) / len(points)
    std_dev = round(variance ** 0.5, 2)
    gp_range = round(max(points) - min(points), 2)

    anchor_courses = [c["course"] for c in valid_courses if c["grade_points"] >= 3.7]
    at_risk_courses = [c["course"] for c in valid_courses if c["grade_points"] < 3.0]

    if std_dev >= 0.7 or (at_risk_courses and gp_range >= 1.5):
        stability_tier = "HIGH_VARIANCE"
    elif std_dev >= 0.35 or at_risk_courses:
        stability_tier = "MODERATE_SPREAD"
    else:
        stability_tier = "CONSISTENT_EXECUTION"

    return {
        "course_count": len(valid_courses),
        "credit_weighted_gpa": weighted_gpa,
        "target_gpa": target,
        "meets_target_gpa": weighted_gpa >= target,
        "gpa_std_dev": std_dev,
        "grade_point_range": gp_range,
        "stability_tier": stability_tier,
        "anchor_courses": anchor_courses,
        "at_risk_courses": at_risk_courses,
    }


def get_course_credit_efficiency_summary(grades, target_gpa=3.5):
    """Evaluate how high-credit courses (>= 3.0 credits) shift weighted vs unweighted GPA."""
    target = round(max(0.0, min(4.0, float(target_gpa))), 2)

    valid_courses = []
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        valid_courses.append({
            "course": getattr(entry, "course", "") or "Course",
            "credits": round(credits, 2),
            "grade": grade_key,
            "grade_points": GRADE_POINTS[grade_key],
        })

    if not valid_courses:
        return {
            "course_count": 0,
            "total_credits": 0.0,
            "credit_weighted_gpa": 0.0,
            "unweighted_gpa": 0.0,
            "high_credit_gpa": 0.0,
            "credit_leverage_delta": 0.0,
            "target_gpa": target,
            "efficiency_tier": "NO_COURSES",
            "high_credit_boosters": [],
            "high_credit_drags": [],
        }

    total_credits = round(sum(c["credits"] for c in valid_courses), 2)
    weighted_gpa = round(
        sum(c["credits"] * c["grade_points"] for c in valid_courses) / total_credits,
        2,
    )
    unweighted_gpa = round(
        sum(c["grade_points"] for c in valid_courses) / len(valid_courses),
        2,
    )
    credit_leverage_delta = round(weighted_gpa - unweighted_gpa, 2)

    high_credit = [c for c in valid_courses if c["credits"] >= 3.0]
    if high_credit:
        hc_credits = sum(c["credits"] for c in high_credit)
        high_credit_gpa = round(
            sum(c["credits"] * c["grade_points"] for c in high_credit) / hc_credits,
            2,
        )
    else:
        high_credit_gpa = weighted_gpa

    high_credit_boosters = [c["course"] for c in high_credit if c["grade_points"] >= target]
    high_credit_drags = [c["course"] for c in high_credit if c["grade_points"] < 3.0]

    if high_credit_drags or credit_leverage_delta <= -0.15:
        efficiency_tier = "HIGH_CREDIT_DRAG"
    elif credit_leverage_delta >= 0.1 and weighted_gpa >= target:
        efficiency_tier = "HIGH_IMPACT_EXECUTION"
    else:
        efficiency_tier = "BALANCED_PORTFOLIO"

    return {
        "course_count": len(valid_courses),
        "total_credits": total_credits,
        "credit_weighted_gpa": weighted_gpa,
        "unweighted_gpa": unweighted_gpa,
        "high_credit_gpa": high_credit_gpa,
        "credit_leverage_delta": credit_leverage_delta,
        "target_gpa": target,
        "efficiency_tier": efficiency_tier,
        "high_credit_boosters": high_credit_boosters,
        "high_credit_drags": high_credit_drags,
    }


def get_course_gpa_leverage_summary(grades, step_gain=0.3):
    """Rank courses by marginal cumulative GPA gain from a targeted grade-point improvement."""
    delta = round(max(0.1, min(1.0, float(step_gain))), 2)

    valid_courses = []
    for entry in grades:
        credits = float(getattr(entry, "credits", 0.0) or 0.0)
        grade_key = (getattr(entry, "grade", "") or "").strip().upper()
        if credits <= 0.0 or grade_key not in GRADE_POINTS:
            continue
        valid_courses.append({
            "course": getattr(entry, "course", "") or "Course",
            "credits": round(credits, 2),
            "grade": grade_key,
            "grade_points": GRADE_POINTS[grade_key],
        })

    if not valid_courses:
        return {
            "course_count": 0,
            "total_credits": 0.0,
            "current_gpa": 0.0,
            "step_gain": delta,
            "top_leverage_course": None,
            "max_marginal_gpa_gain": 0.0,
            "courses": [],
        }

    total_credits = round(sum(c["credits"] for c in valid_courses), 2)
    current_points = sum(c["credits"] * c["grade_points"] for c in valid_courses)
    current_gpa = round(current_points / total_credits, 3)

    ranked = []
    for c in valid_courses:
        improved_gp = min(4.0, c["grade_points"] + delta)
        point_headroom = round(improved_gp - c["grade_points"], 2)
        projected_gpa = round((current_points + c["credits"] * point_headroom) / total_credits, 3)
        marginal_gain = round(projected_gpa - current_gpa, 3)
        ranked.append({
            "course": c["course"],
            "credits": c["credits"],
            "current_grade": c["grade"],
            "point_headroom": point_headroom,
            "projected_gpa": projected_gpa,
            "marginal_gpa_gain": marginal_gain,
        })

    ranked.sort(key=lambda item: (-item["marginal_gpa_gain"], -item["credits"], item["course"]))
    top = ranked[0]
    return {
        "course_count": len(valid_courses),
        "total_credits": total_credits,
        "current_gpa": current_gpa,
        "step_gain": delta,
        "top_leverage_course": top["course"] if top["marginal_gpa_gain"] > 0.0 else None,
        "max_marginal_gpa_gain": top["marginal_gpa_gain"],
        "courses": ranked,
    }








def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)

    login_manager = LoginManager()
    login_manager.login_view = "login"
    login_manager.login_message_category = "info"
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    with app.app_context():
        db.create_all()

    @app.route("/api/health")
    def api_health():
        return jsonify({"status": "healthy", "service": "smart-student-planner"})

    @app.route("/")
    @login_required
    def dashboard():
        tasks = Task.query.filter_by(user_id=current_user.id).order_by(Task.due_date.asc()).all()
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        gpa = calculate_gpa(grades)
        today = datetime.now(timezone.utc).date()
        upcoming = [task for task in tasks if task.due_date and task.due_date <= today + timedelta(days=3)]
        return render_template("dashboard.html", tasks=tasks, grades=grades, gpa=gpa, upcoming=upcoming, today=today)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not username or not email or not password:
                flash("Please complete all fields.", "warning")
            elif password != confirm_password:
                flash("Passwords do not match.", "danger")
            elif User.query.filter((User.username == username) | (User.email == email)).first():
                flash("A user with that name or email already exists.", "danger")
            else:
                hashed_password = generate_password_hash(password)
                user = User(username=username, email=email, password_hash=hashed_password)
                db.session.add(user)
                db.session.commit()
                flash("Your account has been created. Please log in.", "success")
                return redirect(url_for("login"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = User.query.filter_by(email=email).first()

            if user and check_password_hash(user.password_hash, password):
                login_user(user)
                flash(f"Welcome back, {user.username}!", "success")
                return redirect(url_for("dashboard"))

            flash("Email or password is incorrect.", "danger")

        return render_template("login.html")

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("login"))

    @app.route("/tasks/new", methods=["GET", "POST"])
    @login_required
    def new_task():
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            due_date = request.form.get("due_date")
            priority = request.form.get("priority", "Medium")
            status = request.form.get("status", "Not started")

            if not title:
                flash("Task title is required.", "warning")
            else:
                task = Task(
                    user_id=current_user.id,
                    title=title,
                    description=description,
                    due_date=parse_date(due_date),
                    priority=priority,
                    status=status,
                )
                db.session.add(task)
                db.session.commit()
                flash("Task created successfully.", "success")
                return redirect(url_for("dashboard"))

        return render_template("task_form.html", task=None)

    @app.route("/tasks/<int:task_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_task(task_id):
        task = Task.query.filter_by(id=task_id, user_id=current_user.id).first_or_404()

        if request.method == "POST":
            new_title = request.form.get("title", "").strip()
            if not new_title:
                flash("Task title is required.", "warning")
                return render_template("task_form.html", task=task)
            task.title = new_title
            task.description = request.form.get("description", "").strip()
            task.due_date = parse_date(request.form.get("due_date"))
            task.priority = request.form.get("priority", "Medium")
            task.status = request.form.get("status", "Not started")
            db.session.commit()
            flash("Task updated successfully.", "success")
            return redirect(url_for("dashboard"))

        return render_template("task_form.html", task=task)

    @app.route("/tasks/<int:task_id>/delete", methods=["POST"])
    @login_required
    def delete_task(task_id):
        task = Task.query.filter_by(id=task_id, user_id=current_user.id).first_or_404()
        db.session.delete(task)
        db.session.commit()
        flash("Task deleted.", "info")
        return redirect(url_for("dashboard"))

    @app.route("/grades")
    @login_required
    def grades():
        grades = Grade.query.filter_by(user_id=current_user.id).order_by(Grade.course.asc()).all()
        gpa = calculate_gpa(grades)
        return render_template("grades.html", grades=grades, gpa=gpa)

    @app.route("/grades/new", methods=["GET", "POST"])
    @login_required
    def new_grade():
        if request.method == "POST":
            course = request.form.get("course", "").strip()
            credits = request.form.get("credits", "").strip()
            grade_value = request.form.get("grade", "").strip().upper()

            if not course or not credits or not grade_value:
                flash("Please complete all grade fields.", "warning")
            else:
                try:
                    credits_value = float(credits)
                    if credits_value <= 0:
                        raise ValueError
                    if grade_value not in GRADE_POINTS:
                        raise ValueError
                except ValueError:
                    flash("Enter a valid grade and credit value.", "danger")
                else:
                    record = Grade(
                        user_id=current_user.id,
                        course=course,
                        credits=credits_value,
                        grade=grade_value,
                    )
                    db.session.add(record)
                    db.session.commit()
                    flash("Grade recorded successfully.", "success")
                    return redirect(url_for("grades"))

        return render_template("grade_form.html", grade=None)

    @app.route("/grades/<int:grade_id>/delete", methods=["POST"])
    @login_required
    def delete_grade(grade_id):
        grade = Grade.query.filter_by(id=grade_id, user_id=current_user.id).first_or_404()
        db.session.delete(grade)
        db.session.commit()
        flash("Grade deleted.", "info")
        return redirect(url_for("grades"))

    @app.route("/calendar-events")
    @login_required
    def calendar_events():
        events = [
            {
                "title": task.title,
                "due_date": task.due_date.isoformat() if task.due_date else "",
                "priority": task.priority,
                "status": task.status,
            }
            for task in Task.query.filter_by(user_id=current_user.id).all()
            if task.due_date
        ]
        return jsonify(events)

    @app.template_filter("format_date")
    def format_date(value):
        return value.strftime("%Y-%m-%d") if value else ""

    @app.route("/api/stats")
    @login_required
    def api_stats():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        completed = sum(1 for t in tasks if t.status.lower() == "completed")
        today = datetime.now(timezone.utc).date()
        overdue = sum(
            1 for t in tasks
            if t.due_date and t.due_date < today and t.status.lower() != "completed"
        )
        gpa_val = calculate_gpa(grades)
        return jsonify({
            "total_tasks": len(tasks),
            "completed_tasks": completed,
            "pending_tasks": len(tasks) - completed,
            "overdue_tasks": overdue,
            "gpa": gpa_val,
            "courses_recorded": len(grades),
            "academic_standing": get_academic_standing(gpa_val, len(grades)),
        })

    @app.route("/api/tasks/upcoming")
    @login_required
    def api_tasks_upcoming():
        try:
            days = max(1, min(90, int(request.args.get("days", 7))))
        except ValueError:
            days = 7
        today = datetime.now(timezone.utc).date()
        horizon = today + timedelta(days=days)
        tasks = (
            Task.query.filter_by(user_id=current_user.id)
            .order_by(Task.due_date.asc())
            .all()
        )
        upcoming_items = [
            {
                "id": t.id,
                "title": t.title,
                "due_date": t.due_date.isoformat(),
                "priority": t.priority,
                "status": t.status,
            }
            for t in tasks
            if t.due_date and today <= t.due_date <= horizon and t.status.lower() != "completed"
        ]
        return jsonify({"window_days": days, "count": len(upcoming_items), "tasks": upcoming_items})

    @app.route("/api/gpa/target")
    @login_required
    def api_gpa_target():
        try:
            target = max(0.0, min(4.0, float(request.args.get("target", 3.7))))
        except ValueError:
            target = 3.7
        assumed_grade = request.args.get("assumed_grade", "A").strip().upper()
        if assumed_grade not in GRADE_POINTS:
            assumed_grade = "A"

        grades = Grade.query.filter_by(user_id=current_user.id).all()
        current_gpa = calculate_gpa(grades)
        total_credits = round(sum(g.credits for g in grades), 2)
        required_credits = calculate_target_gpa_credits(grades, target, assumed_grade)

        return jsonify({
            "current_gpa": current_gpa,
            "completed_credits": total_credits,
            "academic_standing": get_academic_standing(current_gpa, len(grades)),
            "target_gpa": target,
            "assumed_grade": assumed_grade,
            "required_credits": required_credits,
            "achievable": required_credits is not None,
        })

    @app.route("/api/tasks/priority-breakdown")
    @login_required
    def api_tasks_priority_breakdown():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(summarize_task_priorities(tasks))

    @app.route("/api/grades/distribution")
    @login_required
    def api_grades_distribution():
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(summarize_grade_distribution(grades))

    @app.route("/api/tasks/overdue")
    @login_required
    def api_tasks_overdue():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_overdue_tasks_summary(tasks))

    @app.route("/api/tasks/due-today")
    @login_required
    def api_tasks_due_today():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_due_today_tasks_summary(tasks))

    @app.route("/api/tasks/completed")
    @login_required
    def api_tasks_completed():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_completed_tasks_summary(tasks))

    @app.route("/api/tasks/high-priority-focus")
    @login_required
    def api_tasks_high_priority_focus():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_high_priority_focus_queue(tasks))

    @app.route("/api/tasks/in-progress")
    @login_required
    def api_tasks_in_progress():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_in_progress_tasks_summary(tasks))

    @app.route("/api/tasks/deadline-risk")
    @login_required
    def api_tasks_deadline_risk():
        try:
            days = max(1, min(90, int(request.args.get("days", 7))))
        except ValueError:
            days = 7
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_upcoming_deadline_risk_summary(tasks, window_days=days))

    @app.route("/api/tasks/study-load-forecast")
    @login_required
    def api_tasks_study_load_forecast():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_weekly_study_load_forecast(tasks))

    @app.route("/api/grades/impact-summary")
    @login_required
    def api_grades_impact_summary():
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_course_gpa_impact_summary(grades))

    @app.route("/api/tasks/unscheduled")
    @login_required
    def api_tasks_unscheduled():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_unscheduled_tasks_summary(tasks))

    @app.route("/api/tasks/completion-analytics")
    @login_required
    def api_tasks_completion_analytics():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_task_completion_analytics(tasks))

    @app.route("/api/grades/what-if")
    @login_required
    def api_grades_what_if():
        try:
            credits = float(request.args.get("credits", 3.0))
        except ValueError:
            credits = 3.0
        grade = request.args.get("grade", "A")
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(simulate_term_gpa_impact(grades, additional_credits=credits, expected_grade=grade))

    @app.route("/api/grades/recovery-plan")
    @login_required
    def api_grades_recovery_plan():
        try:
            target = float(request.args.get("target", 3.5))
        except ValueError:
            target = 3.5
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_grade_point_recovery_plan(grades, target_gpa=target))

    @app.route("/api/academic/readiness-scorecard")
    @login_required
    def api_academic_readiness_scorecard():
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_academic_readiness_scorecard(tasks, grades))

    @app.route("/api/tasks/study-allocation-plan")
    @login_required
    def api_tasks_study_allocation_plan():
        try:
            hours = float(request.args.get("hours", 4.0))
        except ValueError:
            hours = 4.0
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_daily_study_allocation_plan(tasks, available_hours=hours))

    @app.route("/api/tasks/deadline-congestion")
    @login_required
    def api_tasks_deadline_congestion():
        try:
            max_per_day = int(request.args.get("max_per_day", 2))
        except ValueError:
            max_per_day = 2
        try:
            window_days = int(request.args.get("window_days", 14))
        except ValueError:
            window_days = 14
        tasks = Task.query.filter_by(user_id=current_user.id).all()
        return jsonify(
            get_deadline_congestion_report(
                tasks,
                max_per_day=max_per_day,
                window_days=window_days,
            )
        )

    @app.route("/api/grades/safety-buffer")
    @login_required
    def api_grades_safety_buffer():
        try:
            min_target_gpa = float(request.args.get("min_target_gpa", 3.0))
        except ValueError:
            min_target_gpa = 3.0
        try:
            next_course_credits = float(request.args.get("next_course_credits", 3.0))
        except ValueError:
            next_course_credits = 3.0
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(
            get_gpa_safety_buffer_report(
                grades,
                min_target_gpa=min_target_gpa,
                next_course_credits=next_course_credits,
            )
        )

    @app.route("/api/grades/honors-eligibility")
    @login_required
    def api_grades_honors_eligibility():
        try:
            honors_gpa = float(request.args.get("honors_gpa", 3.7))
        except ValueError:
            honors_gpa = 3.7
        try:
            min_credits = float(request.args.get("min_credits", 12.0))
        except ValueError:
            min_credits = 12.0
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(
            get_honors_eligibility_tracker(
                grades,
                honors_gpa=honors_gpa,
                min_credits=min_credits,
            )
        )

    @app.route("/api/grades/credit-load-audit")
    @login_required
    def api_grades_credit_load_audit():
        try:
            min_fulltime = float(request.args.get("min_fulltime_credits", 12.0))
        except ValueError:
            min_fulltime = 12.0
        try:
            recommended_max = float(request.args.get("recommended_max_credits", 18.0))
        except ValueError:
            recommended_max = 18.0
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(
            get_credit_load_audit(
                grades,
                min_fulltime_credits=min_fulltime,
                recommended_max_credits=recommended_max,
            )
        )

    @app.route("/api/grades/term-projection")
    @login_required
    def api_grades_term_projection():
        try:
            remaining_credits = float(request.args.get("remaining_credits", 6.0))
        except ValueError:
            remaining_credits = 6.0
        optimistic_grade = request.args.get("optimistic_grade", "A")
        conservative_grade = request.args.get("conservative_grade", "B")
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(
            get_term_gpa_projection_summary(
                grades,
                remaining_credits=remaining_credits,
                optimistic_grade=optimistic_grade,
                conservative_grade=conservative_grade,
            )
        )

    @app.route("/api/grades/stability")
    @login_required
    def api_grades_stability():
        try:
            target_gpa = float(request.args.get("target_gpa", 3.5))
        except ValueError:
            target_gpa = 3.5
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_course_grade_stability_summary(grades, target_gpa=target_gpa))

    @app.route("/api/grades/credit-efficiency")
    @login_required
    def api_grades_credit_efficiency():
        try:
            target_gpa = float(request.args.get("target_gpa", 3.5))
        except ValueError:
            target_gpa = 3.5
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_course_credit_efficiency_summary(grades, target_gpa=target_gpa))

    @app.route("/api/grades/gpa-leverage")
    @login_required
    def api_grades_gpa_leverage():
        try:
            step_gain = float(request.args.get("step_gain", 0.3))
        except ValueError:
            step_gain = 0.3
        grades = Grade.query.filter_by(user_id=current_user.id).all()
        return jsonify(get_course_gpa_leverage_summary(grades, step_gain=step_gain))

    return app

GRADE_POINTS = {
    "A+": 4.0,
    "A": 4.0,
    "A-": 3.7,
    "B+": 3.3,
    "B": 3.0,
    "B-": 2.7,
    "C+": 2.3,
    "C": 2.0,
    "C-": 1.7,
    "D+": 1.3,
    "D": 1.0,
    "F": 0.0,
}

if __name__ == "__main__":
    application = create_app()
    application.run(debug=True)
