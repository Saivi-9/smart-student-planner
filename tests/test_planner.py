from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from app import (
    create_app,
    calculate_gpa,
    calculate_target_gpa_credits,
    get_academic_readiness_scorecard,
    get_academic_standing,
    get_completed_tasks_summary,
    get_course_gpa_impact_summary,
    get_course_gpa_leverage_summary,
    get_course_credit_efficiency_summary,
    get_course_grade_stability_summary,
    get_credit_load_audit,
    get_daily_study_allocation_plan,
    get_deadline_congestion_report,
    get_due_today_tasks_summary,
    get_gpa_safety_buffer_report,
    get_grade_point_recovery_plan,
    get_high_priority_focus_queue,
    get_honors_eligibility_tracker,
    get_in_progress_tasks_summary,
    get_overdue_tasks_summary,
    get_task_completion_analytics,
    get_term_gpa_projection_summary,
    get_unscheduled_tasks_summary,
    get_upcoming_deadline_risk_summary,
    get_weekly_study_load_forecast,
    parse_date,
    simulate_term_gpa_impact,
    summarize_grade_distribution,
    summarize_task_priorities,
    summarize_task_workload,
)


def test_parse_date_valid_and_invalid():
    d = parse_date("2026-11-19")
    assert d is not None
    assert d.year == 2026 and d.month == 11 and d.day == 19
    assert parse_date("invalid-date") is None
    assert parse_date("") is None


def test_calculate_gpa_and_academic_standing():
    entries = [
        SimpleNamespace(grade="A", credits=4.0),
        SimpleNamespace(grade="B", credits=3.0),
    ]
    assert calculate_gpa(entries) == 3.57
    assert calculate_gpa([]) == 0.0
    assert get_academic_standing(3.85, 4) == "Dean's List"
    assert get_academic_standing(3.57, 2) == "Good Standing"
    assert get_academic_standing(1.65, 2) == "Academic Warning"
    assert get_academic_standing(0.0, 0) == "No Grades Recorded"
    # 7 credits totaling 25.0 quality points -> need 3.0 credits of A (4.0) to reach 3.70
    assert calculate_target_gpa_credits(entries, 3.7, "A") == 3.0
    assert calculate_target_gpa_credits(entries, 3.5, "A") == 0.0
    assert calculate_target_gpa_credits(entries, 4.0, "A") is None

    dist = summarize_grade_distribution(entries)
    assert dist["courses_count"] == 2
    assert dist["total_credits"] == 7.0
    assert dist["honors_credits"] == 4.0
    assert dist["satisfactory_credits"] == 3.0
    assert dist["at_risk_credits"] == 0.0
    assert dist["letter_counts"] == {"A": 1, "B": 1}



def test_summarize_task_workload():
    today = datetime(2026, 11, 22, tzinfo=timezone.utc).date()
    sample_tasks = [
        SimpleNamespace(priority="High", status="In progress", due_date=today - timedelta(days=1)),
        SimpleNamespace(priority="High", status="Completed", due_date=today),
        SimpleNamespace(priority="Medium", status="Not started", due_date=today),
    ]
    w = summarize_task_workload(sample_tasks, today=today)
    assert w["total_tasks"] == 3
    assert w["completed_tasks"] == 1
    assert w["pending_tasks"] == 2
    assert w["completion_rate_pct"] == 33.3
    assert w["overdue_tasks"] == 1
    assert w["due_today_tasks"] == 1
    assert w["high_priority_pending"] == 1
    assert w["priority_breakdown"]["High"] == 2


    mock_tasks = [
        SimpleNamespace(priority="High", status="In progress"),
        SimpleNamespace(priority="High", status="Completed"),
        SimpleNamespace(priority="Low", status="Not started"),
    ]
    prio = summarize_task_priorities(mock_tasks)
    assert prio["total_tasks"] == 3
    assert prio["completed_tasks"] == 1
    assert prio["completion_rate_pct"] == 33.3
    assert prio["by_priority"]["High"]["pending"] == 1
    assert prio["by_priority"]["High"]["completed"] == 1
    assert prio["by_priority"]["Low"]["pending"] == 1

    overdue_summary = get_overdue_tasks_summary(
        [
            SimpleNamespace(id=1, title="Lab Report", priority="High", status="In progress", due_date=today - timedelta(days=3)),
            SimpleNamespace(id=2, title="Quiz Prep", priority="Medium", status="Completed", due_date=today - timedelta(days=5)),
        ],
        today=today,
    )
    assert overdue_summary["overdue_count"] == 1
    assert overdue_summary["high_priority_overdue_count"] == 1
    assert overdue_summary["max_days_overdue"] == 3
    assert overdue_summary["tasks"][0]["title"] == "Lab Report"

    due_today_summary = get_due_today_tasks_summary(
        [
            SimpleNamespace(id=3, title="Problem Set 4", priority="High", status="In progress", due_date=today),
            SimpleNamespace(id=4, title="Reading Notes", priority="Low", status="Not started", due_date=today),
            SimpleNamespace(id=5, title="Done Quiz", priority="High", status="Completed", due_date=today),
        ],
        today=today,
    )
    assert due_today_summary["due_today_count"] == 2
    assert due_today_summary["high_priority_due_today_count"] == 1
    assert due_today_summary["tasks"][0]["title"] == "Problem Set 4"

    completed_summary = get_completed_tasks_summary(
        [
            SimpleNamespace(id=5, title="Done Quiz", priority="High", status="Completed", due_date=today),
            SimpleNamespace(id=6, title="Active Lab", priority="Medium", status="In progress", due_date=today),
        ]
    )
    assert completed_summary["completed_count"] == 1
    assert completed_summary["high_priority_completed_count"] == 1
    assert completed_summary["completion_rate_pct"] == 50.0
    assert completed_summary["tasks"][0]["title"] == "Done Quiz"

    focus_queue = get_high_priority_focus_queue(
        [
            SimpleNamespace(id=7, title="Urgent Exam Review", priority="High", status="In progress", due_date=today + timedelta(days=1)),
            SimpleNamespace(id=8, title="Overdue Capstone", priority="High", status="Not started", due_date=today - timedelta(days=2)),
            SimpleNamespace(id=9, title="Routine Reading", priority="Low", status="Not started", due_date=today),
        ],
        today=today,
    )
    assert focus_queue["high_priority_pending_count"] == 2
    assert focus_queue["overdue_high_priority_count"] == 1
    assert focus_queue["next_urgent_task"] == "Overdue Capstone"

    in_progress_summary = get_in_progress_tasks_summary(
        [
            SimpleNamespace(id=10, title="Active Paper Draft", priority="High", status="In progress", due_date=today - timedelta(days=1)),
            SimpleNamespace(id=11, title="Queued Reading", priority="Medium", status="Not started", due_date=today),
        ],
        today=today,
    )
    assert in_progress_summary["in_progress_count"] == 1
    assert in_progress_summary["high_priority_in_progress_count"] == 1
    assert in_progress_summary["overdue_in_progress_count"] == 1
    assert in_progress_summary["tasks"][0]["title"] == "Active Paper Draft"







def test_health_and_auth_flow():
    pytest.importorskip("flask")
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "SECRET_KEY": "test-secret",
    })
    client = app.test_client()

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "healthy"

    # Register & login
    reg = client.post("/register", data={
        "username": "student1",
        "email": "student1@example.com",
        "password": "password123",
        "confirm_password": "password123",
    }, follow_redirects=True)
    assert reg.status_code == 200

    login = client.post("/login", data={
        "email": "student1@example.com",
        "password": "password123",
    }, follow_redirects=True)
    assert login.status_code == 200

    today = datetime.now(timezone.utc).date()
    due_soon = (today + timedelta(days=2)).isoformat()
    overdue_day = (today - timedelta(days=2)).isoformat()

    client.post("/tasks/new", data={
        "title": "Linear Algebra Problem Set",
        "description": "Eigenvalues & SVD",
        "due_date": due_soon,
        "priority": "High",
        "status": "In progress",
    }, follow_redirects=True)

    client.post("/tasks/new", data={
        "title": "Past Due Reading",
        "description": "Chapter 3",
        "due_date": overdue_day,
        "priority": "Medium",
        "status": "Not started",
    }, follow_redirects=True)

    # Reject empty title on edit
    client.post("/tasks/1/edit", data={"title": "   "}, follow_redirects=True)

    upcoming = client.get("/api/tasks/upcoming?days=7")
    assert upcoming.status_code == 200
    upcoming_json = upcoming.get_json()
    assert upcoming_json["count"] == 1
    assert upcoming_json["tasks"][0]["title"] == "Linear Algebra Problem Set"

    stats = client.get("/api/stats")
    assert stats.status_code == 200
    stats_json = stats.get_json()
    assert stats_json["total_tasks"] == 2
    assert stats_json["overdue_tasks"] == 1
    assert stats_json["academic_standing"] == "No Grades Recorded"

    client.post("/grades/new", data={"course": "Algorithms", "credits": "4", "grade": "A"}, follow_redirects=True)
    client.post("/grades/new", data={"course": "Databases", "credits": "3", "grade": "B"}, follow_redirects=True)

    target_res = client.get("/api/gpa/target?target=3.7&assumed_grade=A")
    assert target_res.status_code == 200
    target_json = target_res.get_json()
    assert target_json["current_gpa"] == 3.57
    assert target_json["completed_credits"] == 7.0
    assert target_json["required_credits"] == 3.0
    assert target_json["achievable"] is True

    prio_res = client.get("/api/tasks/priority-breakdown")
    assert prio_res.status_code == 200
    prio_json = prio_res.get_json()
    assert prio_json["total_tasks"] == 2
    assert prio_json["by_priority"]["High"]["pending"] == 1
    assert prio_json["by_priority"]["Medium"]["pending"] == 1

    dist_res = client.get("/api/grades/distribution")
    assert dist_res.status_code == 200
    dist_json = dist_res.get_json()
    assert dist_json["courses_count"] == 2
    assert dist_json["total_credits"] == 7.0
    assert dist_json["honors_credits"] == 4.0
    assert dist_json["satisfactory_credits"] == 3.0
    assert dist_json["at_risk_credits"] == 0.0
    assert dist_json["letter_counts"] == {"A": 1, "B": 1}

    overdue_res = client.get("/api/tasks/overdue")
    assert overdue_res.status_code == 200
    overdue_json = overdue_res.get_json()
    assert overdue_json["overdue_count"] == 1
    assert overdue_json["max_days_overdue"] == 2
    assert overdue_json["tasks"][0]["title"] == "Past Due Reading"
    assert overdue_json["tasks"][0]["days_overdue"] == 2

    today_iso = datetime.now(timezone.utc).date().isoformat()
    client.post("/tasks/new", data={
        "title": "Due Today Lab Quiz",
        "description": "Timed quiz",
        "due_date": today_iso,
        "priority": "High",
        "status": "In progress",
    }, follow_redirects=True)

    due_today_res = client.get("/api/tasks/due-today")
    assert due_today_res.status_code == 200
    due_today_json = due_today_res.get_json()
    assert due_today_json["due_today_count"] == 1
    assert due_today_json["high_priority_due_today_count"] == 1
    assert due_today_json["tasks"][0]["title"] == "Due Today Lab Quiz"

    client.post("/tasks/new", data={
        "title": "Completed Capstone Milestone",
        "description": "Submitted final draft",
        "due_date": today_iso,
        "priority": "High",
        "status": "Completed",
    }, follow_redirects=True)

    completed_res = client.get("/api/tasks/completed")
    assert completed_res.status_code == 200
    completed_json = completed_res.get_json()
    assert completed_json["completed_count"] == 1
    assert completed_json["high_priority_completed_count"] == 1
    assert completed_json["tasks"][0]["title"] == "Completed Capstone Milestone"

    focus_res = client.get("/api/tasks/high-priority-focus")
    assert focus_res.status_code == 200
    focus_json = focus_res.get_json()
    assert focus_json["high_priority_pending_count"] == 2
    assert focus_json["next_urgent_task"] == "Due Today Lab Quiz"

    in_progress_res = client.get("/api/tasks/in-progress")
    assert in_progress_res.status_code == 200
    in_progress_json = in_progress_res.get_json()
    assert in_progress_json["in_progress_count"] == 2
    assert in_progress_json["high_priority_in_progress_count"] == 2
    assert in_progress_json["tasks"][0]["title"] == "Due Today Lab Quiz"

    risk_res = client.get("/api/tasks/deadline-risk?days=7")
    assert risk_res.status_code == 200
    risk_json = risk_res.get_json()
    assert risk_json["window_days"] == 7
    assert risk_json["upcoming_count"] == 2
    assert risk_json["immediate_due_count"] == 1
    assert risk_json["high_priority_upcoming_count"] == 2
    assert risk_json["tasks"][0]["urgency_level"] == "IMMEDIATE"

    helper_risk = get_upcoming_deadline_risk_summary(
        [
            SimpleNamespace(id=1, title="Exam Prep", due_date=today, priority="High", status="In progress"),
            SimpleNamespace(id=2, title="Done HW", due_date=today, priority="Low", status="Completed"),
        ],
        window_days=5,
        today=today,
    )
    assert helper_risk["upcoming_count"] == 1
    assert helper_risk["tasks"][0]["title"] == "Exam Prep"

    forecast_res = client.get("/api/tasks/study-load-forecast")
    assert forecast_res.status_code == 200
    forecast_json = forecast_res.json if hasattr(forecast_res, "json") and isinstance(forecast_res.json, dict) else forecast_res.get_json()
    assert forecast_json["scheduled_7d_count"] == 2
    assert forecast_json["overdue_carryover_count"] == 1
    assert forecast_json["total_7d_effort_points"] == 6
    assert forecast_json["workload_status"] == "MODERATE"
    assert len(forecast_json["daily_breakdown"]) == 7

    helper_forecast = get_weekly_study_load_forecast(
        [
            SimpleNamespace(id=1, title="Algo Exam", due_date=today, priority="High", status="In progress"),
            SimpleNamespace(id=2, title="Lab Report", due_date=today, priority="High", status="Not started"),
            SimpleNamespace(id=3, title="Quiz Review", due_date=today, priority="High", status="Not started"),
            SimpleNamespace(id=4, title="Optional Reading", due_date=None, priority="Low", status="Not started"),
            SimpleNamespace(id=5, title="Finished Task", due_date=today, priority="High", status="Completed"),
        ],
        today=today,
    )
    assert helper_forecast["scheduled_7d_count"] == 3
    assert helper_forecast["unscheduled_pending_count"] == 1
    assert helper_forecast["peak_load_date"] == today.isoformat()
    assert helper_forecast["peak_load_count"] == 3
    assert helper_forecast["workload_status"] == "HEAVY"

    empty_impact = get_course_gpa_impact_summary([])
    assert empty_impact["courses_count"] == 0
    assert empty_impact["cumulative_gpa"] == 0.0
    assert empty_impact["projected_gpa_with_next_a"] == 4.0

    impact_res = client.get("/api/grades/impact-summary")
    assert impact_res.status_code == 200
    impact_json = impact_res.get_json()
    assert impact_json["courses_count"] == 2
    assert impact_json["total_credits"] == 7.0
    assert impact_json["cumulative_gpa"] == 3.57
    assert impact_json["strongest_course"] == "Algorithms"
    assert impact_json["weakest_course"] == "Databases"

    helper_impact = get_course_gpa_impact_summary([
        SimpleNamespace(course="MATH201", credits=4.0, grade="B"),
        SimpleNamespace(course="CS301", credits=4.0, grade="A"),
    ])
    assert helper_impact["cumulative_gpa"] == 3.5
    assert helper_impact["strongest_course"] == "CS301"
    assert helper_impact["weakest_course"] == "MATH201"
    assert helper_impact["projected_gpa_with_next_a"] == 3.64

    helper_unscheduled = get_unscheduled_tasks_summary([
        SimpleNamespace(id=1, title="Organize Lab Notes", priority="Low", status="Not started", due_date=None),
        SimpleNamespace(id=2, title="Draft Thesis Outline", priority="High", status="In progress", due_date=None),
        SimpleNamespace(id=3, title="Completed Backlog Item", priority="High", status="Completed", due_date=None),
        SimpleNamespace(id=4, title="Dated Assignment", priority="Medium", status="Not started", due_date=today),
    ])
    assert helper_unscheduled["unscheduled_count"] == 2
    assert helper_unscheduled["high_priority_unscheduled_count"] == 1
    assert helper_unscheduled["in_progress_unscheduled_count"] == 1
    assert helper_unscheduled["priority_breakdown"] == {"High": 1, "Medium": 0, "Low": 1}
    assert [t["title"] for t in helper_unscheduled["tasks"]] == ["Draft Thesis Outline", "Organize Lab Notes"]

    client.post("/tasks/new", data={
        "title": "Unscheduled Portfolio Update",
        "description": "Add capstone summary",
        "due_date": "",
        "priority": "High",
        "status": "In progress",
    }, follow_redirects=True)

    unscheduled_res = client.get("/api/tasks/unscheduled")
    assert unscheduled_res.status_code == 200
    unscheduled_json = unscheduled_res.get_json()
    assert unscheduled_json["unscheduled_count"] == 1
    assert unscheduled_json["high_priority_unscheduled_count"] == 1
    assert unscheduled_json["in_progress_unscheduled_count"] == 1
    assert unscheduled_json["tasks"][0]["title"] == "Unscheduled Portfolio Update"

    empty_analytics = get_task_completion_analytics([], today=today)
    assert empty_analytics["total_tasks"] == 0
    assert empty_analytics["completion_rate_pct"] == 100.0
    assert empty_analytics["momentum_status"] == "ON_TRACK"

    analytics_res = client.get("/api/tasks/completion-analytics")
    assert analytics_res.status_code == 200
    analytics_json = analytics_res.get_json()
    assert analytics_json["total_tasks"] == 5
    assert analytics_json["completed_count"] == 1
    assert analytics_json["completion_rate_pct"] == 20.0
    assert analytics_json["overdue_incomplete_count"] == 1
    assert analytics_json["momentum_status"] == "NEEDS_ATTENTION"

    empty_sim = simulate_term_gpa_impact([], additional_credits=3.0, expected_grade="B+")
    assert empty_sim["current_gpa"] == 0.0
    assert empty_sim["projected_gpa"] == 3.3
    assert empty_sim["expected_grade"] == "B+"

    what_if_res = client.get("/api/grades/what-if?credits=3&grade=A")
    assert what_if_res.status_code == 200
    what_if_json = what_if_res.get_json()
    assert what_if_json["current_gpa"] == 3.57
    assert what_if_json["projected_gpa"] == 3.7
    assert what_if_json["gpa_delta"] == 0.13

    empty_plan = get_grade_point_recovery_plan([], target_gpa=3.5)
    assert empty_plan["at_or_above_target"] is False
    assert empty_plan["below_target_courses_count"] == 0

    recovery_res = client.get("/api/grades/recovery-plan?target=3.7")
    assert recovery_res.status_code == 200
    recovery_json = recovery_res.get_json()
    assert recovery_json["current_gpa"] == 3.57
    assert recovery_json["gpa_gap_to_target"] == 0.13
    assert recovery_json["at_or_above_target"] is False
    assert recovery_json["below_target_courses_count"] == 1
    assert recovery_json["below_target_courses"][0]["course"] == "Databases"

    empty_scorecard = get_academic_readiness_scorecard([], [], today=today)
    assert empty_scorecard["readiness_score"] == 75.0
    assert empty_scorecard["readiness_tier"] == "STEADY"
    assert "NO_GRADES_RECORDED" in empty_scorecard["risk_flags"]

    thriving_scorecard = get_academic_readiness_scorecard(
        [SimpleNamespace(status="Completed", priority="High", due_date=today)],
        [SimpleNamespace(course="Algorithms", credits=4.0, grade="A")],
        today=today,
    )
    assert thriving_scorecard["readiness_score"] == 100.0
    assert thriving_scorecard["readiness_tier"] == "THRIVING"
    assert thriving_scorecard["risk_flags"] == []

    at_risk_scorecard = get_academic_readiness_scorecard(
        [
            SimpleNamespace(status="Not started", priority="High", due_date=today - timedelta(days=2)),
            SimpleNamespace(status="Not started", priority="High", due_date=today - timedelta(days=1)),
        ],
        [SimpleNamespace(course="Physics", credits=3.0, grade="D")],
        today=today,
    )
    assert at_risk_scorecard["readiness_tier"] == "AT_RISK"
    assert set(at_risk_scorecard["risk_flags"]) == {
        "OVERDUE_TASKS",
        "LOW_HIGH_PRIORITY_COMPLETION",
        "AT_RISK_GRADES",
    }

    scorecard_res = client.get("/api/academic/readiness-scorecard")
    assert scorecard_res.status_code == 200
    scorecard_json = scorecard_res.get_json()
    assert scorecard_json["current_gpa"] == 3.57
    assert scorecard_json["total_tasks"] == 5
    assert scorecard_json["overdue_incomplete_count"] == 1
    assert "OVERDUE_TASKS" in scorecard_json["risk_flags"]

    empty_alloc = get_daily_study_allocation_plan([], available_hours=4.0, today=today)
    assert empty_alloc["active_tasks_count"] == 0
    assert empty_alloc["allocated_hours_total"] == 0.0
    assert empty_alloc["unallocated_hours"] == 4.0
    assert empty_alloc["overload_warning"] is False

    sample_alloc = get_daily_study_allocation_plan(
        [
            SimpleNamespace(title="Overdue Exam Prep", priority="High", status="In progress", due_date=today - timedelta(days=1)),
            SimpleNamespace(title="Low Future Reading", priority="Low", status="Not started", due_date=today + timedelta(days=10)),
            SimpleNamespace(title="Already Done", priority="High", status="Completed", due_date=today),
        ],
        available_hours=5.0,
        today=today,
    )
    assert sample_alloc["active_tasks_count"] == 2
    assert sample_alloc["overload_warning"] is True
    assert sample_alloc["allocations"][0]["title"] == "Overdue Exam Prep"
    assert sample_alloc["allocations"][0]["urgency_bucket"] == "OVERDUE"
    assert sample_alloc["allocations"][0]["allocated_hours"] == 4.5
    assert sample_alloc["allocations"][1]["allocated_hours"] == 0.5

    alloc_res = client.get("/api/tasks/study-allocation-plan?hours=6")
    assert alloc_res.status_code == 200
    alloc_json = alloc_res.get_json()
    assert alloc_json["available_hours"] == 6.0
    assert alloc_json["active_tasks_count"] == 4
    assert len(alloc_json["allocations"]) == 4
    assert alloc_json["allocations"][0]["allocated_hours"] >= alloc_json["allocations"][-1]["allocated_hours"]

    empty_cong = get_deadline_congestion_report([], max_per_day=2, window_days=14, today=today)
    assert empty_cong["total_scheduled_in_window"] == 0
    assert empty_cong["congested_days_count"] == 0
    assert empty_cong["peak_day"] is None
    assert empty_cong["congestion_level"] == "NONE"

    day2 = today + timedelta(days=2)
    day5 = today + timedelta(days=5)
    sample_cong = get_deadline_congestion_report(
        [
            SimpleNamespace(title="Lab 1", priority="High", status="Not started", due_date=day2),
            SimpleNamespace(title="Lab 2", priority="High", status="In progress", due_date=day2),
            SimpleNamespace(title="Quiz 1", priority="Medium", status="Not started", due_date=day2),
            SimpleNamespace(title="Essay", priority="Low", status="Not started", due_date=day5),
            SimpleNamespace(title="Finished", priority="High", status="Completed", due_date=day2),
            SimpleNamespace(title="Far Future", priority="Low", status="Not started", due_date=today + timedelta(days=30)),
        ],
        max_per_day=2,
        window_days=14,
        today=today,
    )
    assert sample_cong["total_scheduled_in_window"] == 4
    assert sample_cong["unique_due_dates"] == 2
    assert sample_cong["congested_days_count"] == 1
    assert sample_cong["peak_day"] == day2.isoformat()
    assert sample_cong["peak_task_count"] == 3
    assert sample_cong["congestion_level"] == "HIGH"
    assert sample_cong["congested_dates"][0]["excess_tasks"] == 1
    assert sample_cong["congested_dates"][0]["high_priority_count"] == 2

    cong_res = client.get("/api/tasks/deadline-congestion?max_per_day=1&window_days=14")
    assert cong_res.status_code == 200
    cong_json = cong_res.get_json()
    assert cong_json["max_per_day"] == 1
    assert cong_json["window_days"] == 14
    assert "congestion_level" in cong_json
    assert "congested_dates" in cong_json

    empty_buf = get_gpa_safety_buffer_report([], min_target_gpa=3.0, next_course_credits=3.0)
    assert empty_buf["buffer_status"] == "NO_GRADES"
    assert empty_buf["min_next_letter_grade"] == "B"

    comfortable_buf = get_gpa_safety_buffer_report(
        [
            SimpleNamespace(grade="A", credits=4.0),
            SimpleNamespace(grade="A-", credits=3.0),
        ],
        min_target_gpa=3.0,
        next_course_credits=3.0,
    )
    assert comfortable_buf["current_gpa"] == 3.87
    assert comfortable_buf["gpa_margin"] == 0.87
    assert comfortable_buf["buffer_status"] == "COMFORTABLE"
    assert comfortable_buf["min_next_grade_points"] == 0.97
    assert comfortable_buf["min_next_letter_grade"] == "D"

    critical_buf = get_gpa_safety_buffer_report(
        [
            SimpleNamespace(grade="C", credits=6.0),
            SimpleNamespace(grade="C", credits=6.0),
        ],
        min_target_gpa=3.5,
        next_course_credits=3.0,
    )
    assert critical_buf["buffer_status"] == "CRITICAL"
    assert critical_buf["min_next_letter_grade"] is None

    buf_res = client.get("/api/grades/safety-buffer?min_target_gpa=3.0&next_course_credits=3")
    assert buf_res.status_code == 200
    buf_json = buf_res.get_json()
    assert buf_json["min_target_gpa"] == 3.0
    assert buf_json["next_course_credits"] == 3.0
    assert "buffer_status" in buf_json
    assert "min_next_letter_grade" in buf_json

    empty_honors = get_honors_eligibility_tracker([], honors_gpa=3.7, min_credits=12.0)
    assert empty_honors["eligibility_status"] == "NO_GRADES"
    assert empty_honors["eligible_now"] is False
    assert empty_honors["credits_remaining"] == 12.0

    need_credits_honors = get_honors_eligibility_tracker(
        [
            SimpleNamespace(grade="A", credits=4.0),
            SimpleNamespace(grade="A-", credits=4.0),
        ],
        honors_gpa=3.7,
        min_credits=12.0,
    )
    assert need_credits_honors["current_gpa"] == 3.85
    assert need_credits_honors["credits_remaining"] == 4.0
    assert need_credits_honors["credits_of_a_needed"] == 0.0
    assert need_credits_honors["eligible_now"] is False
    assert need_credits_honors["eligibility_status"] == "NEEDS_MORE_CREDITS"

    eligible_honors = get_honors_eligibility_tracker(
        [
            SimpleNamespace(grade="A", credits=6.0),
            SimpleNamespace(grade="A-", credits=6.0),
        ],
        honors_gpa=3.7,
        min_credits=12.0,
    )
    assert eligible_honors["eligible_now"] is True
    assert eligible_honors["eligibility_status"] == "HONORS_ELIGIBLE"

    below_gpa_honors = get_honors_eligibility_tracker(
        [
            SimpleNamespace(grade="B", credits=6.0),
            SimpleNamespace(grade="B", credits=6.0),
        ],
        honors_gpa=3.7,
        min_credits=12.0,
    )
    assert below_gpa_honors["eligible_now"] is False
    assert below_gpa_honors["eligibility_status"] == "BELOW_GPA_THRESHOLD"
    assert below_gpa_honors["credits_of_a_needed"] == 28.0

    honors_res = client.get("/api/grades/honors-eligibility?honors_gpa=3.7&min_credits=12")
    assert honors_res.status_code == 200
    honors_json = honors_res.get_json()
    assert honors_json["honors_gpa_threshold"] == 3.7
    assert honors_json["min_credits_required"] == 12.0
    assert "eligibility_status" in honors_json
    assert "eligible_now" in honors_json

    empty_load = get_credit_load_audit([])
    assert empty_load["load_status"] == "NO_COURSES"
    assert empty_load["total_credits"] == 0.0
    assert empty_load["credits_to_fulltime"] == 12.0
    assert empty_load["heaviest_course"] is None

    part_time_load = get_credit_load_audit([
        SimpleNamespace(course="CS 101", grade="A", credits=4.0),
        SimpleNamespace(course="MATH 101", grade="B+", credits=3.0),
    ])
    assert part_time_load["load_status"] == "PART_TIME"
    assert part_time_load["total_credits"] == 7.0
    assert part_time_load["credits_to_fulltime"] == 5.0
    assert part_time_load["heaviest_course"]["course"] == "CS 101"

    overloaded = get_credit_load_audit([
        SimpleNamespace(course="CS 301", grade="A", credits=5.0),
        SimpleNamespace(course="CS 302", grade="B", credits=5.0),
        SimpleNamespace(course="MATH 301", grade="A-", credits=5.0),
        SimpleNamespace(course="PHYS 201", grade="B+", credits=5.0),
    ])
    assert overloaded["load_status"] == "OVERLOADED"
    assert overloaded["overload_credits"] == 2.0
    assert overloaded["average_course_credits"] == 5.0

    load_res = client.get("/api/grades/credit-load-audit?min_fulltime_credits=12&recommended_max_credits=18")
    assert load_res.status_code == 200
    load_json = load_res.get_json()
    assert load_json["min_fulltime_credits"] == 12.0
    assert load_json["recommended_max_credits"] == 18.0
    assert "load_status" in load_json
    assert "heaviest_course" in load_json

    empty_proj = get_term_gpa_projection_summary([])
    assert empty_proj["current_gpa"] == 0.0
    assert empty_proj["completed_credits"] == 0.0
    assert empty_proj["optimistic_gpa"] == 4.0
    assert empty_proj["conservative_gpa"] == 3.0
    assert empty_proj["midpoint_gpa"] == 3.5
    assert empty_proj["gpa_spread"] == 1.0
    assert empty_proj["honors_reachable"] is True

    proj = get_term_gpa_projection_summary(
        [
            SimpleNamespace(course="CS 201", grade="A-", credits=4.0),
            SimpleNamespace(course="MATH 201", grade="B+", credits=4.0),
        ],
        remaining_credits=8.0,
        optimistic_grade="A",
        conservative_grade="B",
    )
    assert proj["current_gpa"] == 3.5
    assert proj["completed_credits"] == 8.0
    assert proj["projected_total_credits"] == 16.0
    assert proj["optimistic_gpa"] == 3.75
    assert proj["conservative_gpa"] == 3.25
    assert proj["midpoint_gpa"] == 3.5
    assert proj["gpa_spread"] == 0.5
    assert proj["honors_reachable"] is True

    proj_res = client.get("/api/grades/term-projection?remaining_credits=6&optimistic_grade=A&conservative_grade=B")
    assert proj_res.status_code == 200
    proj_json = proj_res.get_json()
    assert proj_json["remaining_credits"] == 6.0
    assert proj_json["optimistic_gpa"] >= proj_json["conservative_gpa"]
    assert "honors_reachable" in proj_json

    empty_stab = get_course_grade_stability_summary([])
    assert empty_stab["course_count"] == 0
    assert empty_stab["stability_tier"] == "NO_COURSES"

    mixed_stab = get_course_grade_stability_summary(
        [
            SimpleNamespace(course="CS 301", grade="A", credits=3.0),
            SimpleNamespace(course="PHYS 101", grade="C", credits=3.0),
        ],
        target_gpa=3.2,
    )
    assert mixed_stab["course_count"] == 2
    assert mixed_stab["credit_weighted_gpa"] == 3.0
    assert mixed_stab["meets_target_gpa"] is False
    assert mixed_stab["gpa_std_dev"] == 1.0
    assert mixed_stab["grade_point_range"] == 2.0
    assert mixed_stab["stability_tier"] == "HIGH_VARIANCE"
    assert mixed_stab["anchor_courses"] == ["CS 301"]
    assert mixed_stab["at_risk_courses"] == ["PHYS 101"]

    stab_res = client.get("/api/grades/stability?target_gpa=3.4")
    assert stab_res.status_code == 200
    stab_json = stab_res.get_json()
    assert stab_json["target_gpa"] == 3.4
    assert "stability_tier" in stab_json

    empty_eff = get_course_credit_efficiency_summary([])
    assert empty_eff["course_count"] == 0
    assert empty_eff["efficiency_tier"] == "NO_COURSES"

    leveraged_eff = get_course_credit_efficiency_summary(
        [
            SimpleNamespace(course="CS 401", grade="A", credits=4.0),
            SimpleNamespace(course="ART 101", grade="B", credits=1.0),
        ],
        target_gpa=3.5,
    )
    assert leveraged_eff["total_credits"] == 5.0
    assert leveraged_eff["credit_weighted_gpa"] == 3.8
    assert leveraged_eff["unweighted_gpa"] == 3.5
    assert leveraged_eff["credit_leverage_delta"] == 0.3
    assert leveraged_eff["high_credit_gpa"] == 4.0
    assert leveraged_eff["efficiency_tier"] == "HIGH_IMPACT_EXECUTION"
    assert leveraged_eff["high_credit_boosters"] == ["CS 401"]
    assert leveraged_eff["high_credit_drags"] == []

    eff_res = client.get("/api/grades/credit-efficiency?target_gpa=3.5")
    assert eff_res.status_code == 200
    eff_json = eff_res.get_json()
    assert eff_json["target_gpa"] == 3.5
    assert "efficiency_tier" in eff_json

    empty_lev = get_course_gpa_leverage_summary([])
    assert empty_lev["course_count"] == 0
    assert empty_lev["top_leverage_course"] is None

    lev = get_course_gpa_leverage_summary(
        [
            SimpleNamespace(course="CS 402", grade="B", credits=4.0),
            SimpleNamespace(course="HIST 101", grade="A", credits=2.0),
        ],
        step_gain=0.3,
    )
    assert lev["course_count"] == 2
    assert lev["total_credits"] == 6.0
    assert lev["top_leverage_course"] == "CS 402"
    assert lev["max_marginal_gpa_gain"] == 0.2
    assert lev["courses"][0]["marginal_gpa_gain"] == 0.2
    assert lev["courses"][1]["marginal_gpa_gain"] == 0.0

    lev_res = client.get("/api/grades/gpa-leverage?step_gain=0.3")
    assert lev_res.status_code == 200
    lev_json = lev_res.get_json()
    assert lev_json["step_gain"] == 0.3
    assert "courses" in lev_json






