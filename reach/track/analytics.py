"""Reach Track: Analytics, KPI Aggregations & Rejection Analysis.

Provides data queries for:
- Dashboard status and KPI counters (get_stats)
- Aggregate conversion analytics and daily timelines (get_analytics_summary)
- Distinct locations and rejection reasons with experience classification
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from psycopg2.extras import RealDictCursor
from reach.core.db import DEFAULT_DB_URL, get_connection
from reach.core.text import is_experience_rejection


def get_rejection_reasons_with_counts(db_url: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieve distinct cancellation/rejection reasons with their post counts for dropdown filtering in UI."""
    sql = """
        SELECT TRIM(rejection_reason) AS reason, COUNT(*) AS count
        FROM posts
        WHERE status = 'REJECTED'
          AND rejection_reason IS NOT NULL
          AND TRIM(rejection_reason) != ''
        GROUP BY TRIM(rejection_reason)
        ORDER BY count DESC, reason ASC;
    """
    try:
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall()
                return [
                    {
                        "reason": r[0],
                        "count": int(r[1]),
                        "is_experience": is_experience_rejection(r[0]),
                    }
                    for r in rows
                    if r[0]
                ]
    except Exception as e:
        print(f"Error fetching rejection reasons with counts: {e}")
        return []


def get_distinct_rejection_reasons(db_url: Optional[str] = None) -> List[str]:
    """Retrieve list of distinct cancellation/rejection reasons for dropdown filtering in UI."""
    items = get_rejection_reasons_with_counts(db_url)
    return [item["reason"] for item in items]


def get_distinct_locations(db_url: Optional[str] = None) -> List[str]:
    """Retrieve list of distinct job locations saved in the database."""
    sql = """
        SELECT DISTINCT TRIM(location) AS loc
        FROM posts
        WHERE location IS NOT NULL AND TRIM(location) != ''
        ORDER BY loc ASC;
    """
    try:
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall()
                return [r[0] for r in rows if r[0]]
    except Exception as e:
        print(f"Error fetching distinct locations: {e}")
        return []


def get_stats(db_url: Optional[str] = None) -> Dict[str, int]:
    """Retrieve aggregate status counts for dashboard display."""
    sql = """
    SELECT
        COUNT(*) AS total_posts,
        COUNT(*) FILTER (WHERE category = 'EMAIL_OUTREACH' OR array_length(contact_emails, 1) > 0) AS email_outreach_total,
        COUNT(*) FILTER (WHERE (category = 'EMAIL_OUTREACH' OR array_length(contact_emails, 1) > 0) AND status IN ('DISCOVERED', 'SELECTED') AND (generated_body IS NULL OR generated_body = '')) AS pending_generation,
        COUNT(*) FILTER (WHERE status = 'EMAIL_GENERATED') AS emails_generated,
        COUNT(*) FILTER (WHERE status = 'SENT') AS applications_sent,
        COUNT(*) FILTER (WHERE status IN ('DISCOVERED', 'SELECTED')) AS discovered_total,
        COUNT(*) FILTER (WHERE status = 'REJECTED') AS rejected_total,
        COUNT(*) FILTER (WHERE status IN ('SENT', 'REJECTED')) AS others_total,
        COUNT(*) FILTER (WHERE category = 'DRAFT_PORTAL') AS draft_portal_total,
        COUNT(*) FILTER (WHERE category = 'EASY_APPLY') AS easy_apply_total,
        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'DISCOVERED') AS easy_apply_pending,
        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE') AS easy_apply_questionnaire,
        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'APPLIED') AS easy_apply_applied,
        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY') AS indeed_total,
        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'DISCOVERED') AS indeed_pending,
        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE') AS indeed_questionnaire,
        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'APPLIED') AS indeed_applied,
        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'NOT_FOUND') AS indeed_not_found,
        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND array_length(contact_emails, 1) > 0) AS indeed_emails_harvested,
        COUNT(*) FILTER (WHERE is_potential_spam = TRUE) AS potential_spam_total,
        COUNT(*) FILTER (WHERE array_length(contact_emails, 1) > 0) AS with_emails,
        COUNT(*) FILTER (WHERE status = 'REJECTED' AND (rejection_reason = 'Experience Requirement Mismatch' OR rejection_reason ILIKE '%experience%')) AS experience_cancelled_total
    FROM posts;
    """
    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql)
            row = cur.fetchone()
            stats = dict(row) if row else {
                "total_posts": 0,
                "email_outreach_total": 0,
                "pending_generation": 0,
                "emails_generated": 0,
                "applications_sent": 0,
                "discovered_total": 0,
                "rejected_total": 0,
                "others_total": 0,
                "draft_portal_total": 0,
                "easy_apply_total": 0,
                "easy_apply_pending": 0,
                "easy_apply_questionnaire": 0,
                "easy_apply_applied": 0,
                "indeed_total": 0,
                "indeed_pending": 0,
                "indeed_questionnaire": 0,
                "indeed_applied": 0,
                "indeed_not_found": 0,
                "indeed_emails_harvested": 0,
                "potential_spam_total": 0,
                "with_emails": 0,
                "experience_cancelled_total": 0,
            }
            if "others_total" not in stats:
                stats["others_total"] = (stats.get("applications_sent") or 0) + (stats.get("rejected_total") or 0)
            if "potential_spam_total" not in stats:
                stats["potential_spam_total"] = 0
            if "with_emails" not in stats:
                stats["with_emails"] = stats.get("email_outreach_total") or 0
            if "experience_cancelled_total" not in stats:
                stats["experience_cancelled_total"] = 0
            try:
                from src.db.question_bank import get_unanswered_screening_questions_count
                stats["question_bank_pending"] = get_unanswered_screening_questions_count()
            except Exception:
                stats["question_bank_pending"] = 0
            try:
                from reach.screening.dismissed import get_dismissed_roles_stats
                d_stats = get_dismissed_roles_stats(db_url=db_url)
                stats["dismissed_roles_total"] = d_stats.get("total", 0)
            except Exception:
                stats["dismissed_roles_total"] = 0
            return stats


def get_analytics_summary(days: Optional[int] = 30, db_url: Optional[str] = None) -> Dict[str, Any]:
    """Retrieve aggregated analytics for dashboard metrics."""
    cutoff_date = None
    date_labels = []
    is_today_only = (days == 1)

    effective_days = days if (days and days > 0) else None
    today = datetime.now().date()

    if is_today_only:
        cutoff_date = today.strftime('%Y-%m-%d')
        current_hour = datetime.now().hour
        max_h = max(12, current_hour + 1)
        date_labels = [f"{h:02d}:00" for h in range(min(24, max_h))]
    elif effective_days:
        cutoff_date = (today - timedelta(days=effective_days - 1)).strftime('%Y-%m-%d')
        date_labels = [(today - timedelta(days=i)).strftime('%Y-%m-%d') for i in range(effective_days - 1, -1, -1)]

    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # 1. Summary KPIs
            if cutoff_date:
                cur.execute("""
                    SELECT
                        COUNT(*) FILTER (WHERE created_at >= %s::date) AS total_scraped,
                        COUNT(*) FILTER (WHERE array_length(contact_emails, 1) > 0 AND created_at >= %s::date) AS with_emails,
                        COUNT(*) FILTER (WHERE status = 'SENT' AND COALESCE(sent_at, updated_at, created_at) >= %s::date) AS total_sent,
                        COUNT(*) FILTER (WHERE status = 'EMAIL_GENERATED' AND updated_at >= %s::date) AS total_drafted,
                        COUNT(*) FILTER (WHERE status = 'REJECTED' AND updated_at >= %s::date) AS total_rejected,
                        COUNT(*) FILTER (WHERE is_potential_spam = TRUE AND created_at >= %s::date) AS potential_spam_total,
                        COUNT(*) FILTER (WHERE status IN ('DISCOVERED', 'SELECTED')) AS pending_review,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND created_at >= %s::date) AS easy_apply_total,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'APPLIED' AND COALESCE(sent_at, updated_at, created_at) >= %s::date) AS easy_apply_applied,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE' AND updated_at >= %s::date) AS easy_apply_screened,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status IN ('DISCOVERED', 'READY')) AS easy_apply_ready,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND created_at >= %s::date) AS indeed_total,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'APPLIED' AND COALESCE(sent_at, updated_at, created_at) >= %s::date) AS indeed_applied,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE' AND updated_at >= %s::date) AS indeed_screened,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status IN ('DISCOVERED', 'READY')) AS indeed_ready,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND array_length(contact_emails, 1) > 0 AND created_at >= %s::date) AS indeed_emails_harvested
                    FROM posts;
                """, (cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date, cutoff_date))
            else:
                cur.execute("""
                    SELECT
                        COUNT(*) AS total_scraped,
                        COUNT(*) FILTER (WHERE array_length(contact_emails, 1) > 0) AS with_emails,
                        COUNT(*) FILTER (WHERE status = 'SENT') AS total_sent,
                        COUNT(*) FILTER (WHERE status = 'EMAIL_GENERATED') AS total_drafted,
                        COUNT(*) FILTER (WHERE status = 'REJECTED') AS total_rejected,
                        COUNT(*) FILTER (WHERE is_potential_spam = TRUE) AS potential_spam_total,
                        COUNT(*) FILTER (WHERE status IN ('DISCOVERED', 'SELECTED')) AS pending_review,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY') AS easy_apply_total,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'APPLIED') AS easy_apply_applied,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE') AS easy_apply_screened,
                        COUNT(*) FILTER (WHERE category = 'EASY_APPLY' AND status IN ('DISCOVERED', 'READY')) AS easy_apply_ready,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY') AS indeed_total,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'APPLIED') AS indeed_applied,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE') AS indeed_screened,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND status IN ('DISCOVERED', 'READY')) AS indeed_ready,
                        COUNT(*) FILTER (WHERE category = 'INDEED_APPLY' AND array_length(contact_emails, 1) > 0) AS indeed_emails_harvested
                    FROM posts;
                """)
            kpi_row = dict(cur.fetchone() or {})
            total_scraped = kpi_row.get("total_scraped") or 0
            with_emails = kpi_row.get("with_emails") or 0
            total_sent = kpi_row.get("total_sent") or 0
            total_drafted = kpi_row.get("total_drafted") or 0
            total_rejected = kpi_row.get("total_rejected") or 0

            email_rate = round((with_emails / total_scraped * 100), 1) if total_scraped > 0 else 0.0
            sent_conversion = round((total_sent / total_scraped * 100), 1) if total_scraped > 0 else 0.0

            try:
                from src.services.question_bank_service import get_aggregated_question_bank
                qbank = get_aggregated_question_bank()
                total_questions = qbank.get("total_count", 0)
                answered_questions = qbank.get("answered_count", 0)
                pending_questions = qbank.get("pending_count", 0)
            except Exception:
                total_questions = 0
                answered_questions = 0
                pending_questions = 0

            # 2. Daily Applied Timeline (Outreach Emails + Easy Apply Submissions)
            if is_today_only:
                cur.execute("""
                    SELECT TO_CHAR(COALESCE(sent_at, updated_at, created_at), 'HH24:00') AS hr, COUNT(*) AS count
                    FROM posts
                    WHERE (status = 'SENT' OR status = 'APPLIED')
                      AND COALESCE(sent_at, updated_at, created_at) >= %s::date
                    GROUP BY hr
                    ORDER BY hr ASC;
                """, (cutoff_date,))
                applied_map = {r["hr"]: int(r["count"]) for r in cur.fetchall()}

                cur.execute("""
                    SELECT TO_CHAR(created_at, 'HH24:00') AS hr, COUNT(*) AS count
                    FROM posts
                    WHERE created_at >= %s::date
                    GROUP BY hr
                    ORDER BY hr ASC;
                """, (cutoff_date,))
                scraped_map = {r["hr"]: int(r["count"]) for r in cur.fetchall()}

                timeline_applied = []
                timeline_scraped = []
                for hr in date_labels:
                    timeline_applied.append({"date": f"{cutoff_date} {hr}", "label": hr, "count": applied_map.get(hr, 0)})
                    timeline_scraped.append({"date": f"{cutoff_date} {hr}", "label": hr, "count": scraped_map.get(hr, 0)})
            else:
                if cutoff_date:
                    cur.execute("""
                        SELECT TO_CHAR(COALESCE(sent_at, updated_at, created_at), 'YYYY-MM-DD') AS day, COUNT(*) AS count
                        FROM posts
                        WHERE (status = 'SENT' OR status = 'APPLIED')
                          AND COALESCE(sent_at, updated_at, created_at) >= %s::date
                        GROUP BY day
                        ORDER BY day ASC;
                    """, (cutoff_date,))
                    applied_map = {r["day"]: int(r["count"]) for r in cur.fetchall()}

                    cur.execute("""
                        SELECT TO_CHAR(created_at, 'YYYY-MM-DD') AS day, COUNT(*) AS count
                        FROM posts
                        WHERE created_at >= %s::date
                        GROUP BY day
                        ORDER BY day ASC;
                    """, (cutoff_date,))
                    scraped_map = {r["day"]: int(r["count"]) for r in cur.fetchall()}
                else:
                    cur.execute("""
                        SELECT TO_CHAR(COALESCE(sent_at, updated_at, created_at), 'YYYY-MM-DD') AS day, COUNT(*) AS count
                        FROM posts
                        WHERE (status = 'SENT' OR status = 'APPLIED')
                          AND COALESCE(sent_at, updated_at, created_at) IS NOT NULL
                        GROUP BY day
                        ORDER BY day ASC;
                    """)
                    applied_map = {r["day"]: int(r["count"]) for r in cur.fetchall()}

                    cur.execute("""
                        SELECT TO_CHAR(created_at, 'YYYY-MM-DD') AS day, COUNT(*) AS count
                        FROM posts
                        WHERE created_at IS NOT NULL
                        GROUP BY day
                        ORDER BY day ASC;
                    """)
                    scraped_map = {r["day"]: int(r["count"]) for r in cur.fetchall()}

                if not date_labels:
                    all_dates = sorted(set(list(applied_map.keys()) + list(scraped_map.keys())))
                    if not all_dates:
                        all_dates = [datetime.now().strftime('%Y-%m-%d')]
                    date_labels = all_dates

                timeline_applied = []
                timeline_scraped = []
                for d in date_labels:
                    try:
                        dt_obj = datetime.strptime(d, '%Y-%m-%d')
                        lbl = dt_obj.strftime('%b %d')
                    except Exception:
                        lbl = d
                    timeline_applied.append({"date": d, "label": lbl, "count": applied_map.get(d, 0)})
                    timeline_scraped.append({"date": d, "label": lbl, "count": scraped_map.get(d, 0)})

            # 4. Application Status Breakdown
            if cutoff_date:
                cur.execute("""
                    SELECT status, COUNT(*) AS count
                    FROM posts
                    WHERE COALESCE(sent_at, updated_at, created_at) >= %s::date
                    GROUP BY status
                    ORDER BY count DESC;
                """, (cutoff_date,))
            else:
                cur.execute("""
                    SELECT status, COUNT(*) AS count
                    FROM posts
                    GROUP BY status
                    ORDER BY count DESC;
                """)
            status_colors = {
                "SENT": "#10b981",                   # Emerald
                "APPLIED": "#10b981",                # Emerald (Easy Apply)
                "EMAIL_GENERATED": "#6366f1",        # Indigo
                "DISCOVERED": "#0ea5e9",             # Sky blue
                "READY": "#38bdf8",                  # Light Sky
                "GENERATING_EMAIL": "#f59e0b",       # Amber
                "REQUIRES_QUESTIONNAIRE": "#f59e0b", # Amber
                "REJECTED": "#f43f5e",               # Rose
                "NOT_FOUND": "#64748b",              # Slate
                "SELECTED": "#8b5cf6",               # Purple
            }
            status_labels = {
                "SENT": "Email Outreach Sent",
                "APPLIED": "Easy Apply Submitted",
                "EMAIL_GENERATED": "AI Drafts Ready",
                "DISCOVERED": "Discovered Leads",
                "READY": "Ready to Apply",
                "GENERATING_EMAIL": "Generating Draft",
                "REQUIRES_QUESTIONNAIRE": "Screening Questionnaire",
                "REJECTED": "Cancelled / Discarded",
                "NOT_FOUND": "Closed / Not Found",
                "SELECTED": "Selected",
            }
            raw_statuses = cur.fetchall()
            status_breakdown = []
            for r in raw_statuses:
                st = r["status"]
                status_breakdown.append({
                    "status": st,
                    "label": status_labels.get(st, st),
                    "count": int(r["count"]),
                    "color": status_colors.get(st, "#64748b")
                })

            # 5. Scraper Sources Breakdown
            if cutoff_date:
                cur.execute("""
                    SELECT 
                        CASE 
                            WHEN post_url LIKE 'https://infopark.in%%' THEN 'Infopark Kochi'
                            WHEN post_url LIKE 'manual://%%' THEN 'Manual Input'
                            WHEN post_url LIKE 'direct://%%' THEN 'Direct Outreach'
                            ELSE 'LinkedIn'
                        END AS source,
                        COUNT(*) AS total_scraped,
                        COUNT(*) FILTER (WHERE array_length(contact_emails, 1) > 0) AS with_emails,
                        COUNT(*) FILTER (WHERE status = 'SENT') AS total_sent,
                        COUNT(*) FILTER (WHERE status = 'REJECTED') AS total_rejected
                    FROM posts
                    WHERE created_at >= %s::date
                    GROUP BY 1
                    ORDER BY total_scraped DESC;
                """, (cutoff_date,))
            else:
                cur.execute("""
                    SELECT 
                        CASE 
                            WHEN post_url LIKE 'https://infopark.in%%' THEN 'Infopark Kochi'
                            WHEN post_url LIKE 'manual://%%' THEN 'Manual Input'
                            WHEN post_url LIKE 'direct://%%' THEN 'Direct Outreach'
                            ELSE 'LinkedIn'
                        END AS source,
                        COUNT(*) AS total_scraped,
                        COUNT(*) FILTER (WHERE array_length(contact_emails, 1) > 0) AS with_emails,
                        COUNT(*) FILTER (WHERE status = 'SENT') AS total_sent,
                        COUNT(*) FILTER (WHERE status = 'REJECTED') AS total_rejected
                    FROM posts
                    GROUP BY 1
                    ORDER BY total_scraped DESC;
                """)
            source_breakdown = [dict(r) for r in cur.fetchall()]

            # 6. Rejection / Spam Reasons Breakdown
            if cutoff_date:
                cur.execute("""
                    SELECT 
                        COALESCE(NULLIF(TRIM(rejection_reason), ''), 'Not Specified') AS reason,
                        COUNT(*) AS count
                    FROM posts
                    WHERE status = 'REJECTED' AND updated_at >= %s::date
                    GROUP BY 1
                    ORDER BY count DESC;
                """, (cutoff_date,))
            else:
                cur.execute("""
                    SELECT 
                        COALESCE(NULLIF(TRIM(rejection_reason), ''), 'Not Specified') AS reason,
                        COUNT(*) AS count
                    FROM posts
                    WHERE status = 'REJECTED'
                    GROUP BY 1
                    ORDER BY count DESC;
                """)
            rejection_reasons = [dict(r) for r in cur.fetchall()]

            # 7. Experience Distribution
            if cutoff_date:
                cur.execute("""
                    SELECT 
                        CASE 
                            WHEN is_fresher = TRUE OR (max_experience IS NOT NULL AND max_experience <= 1) THEN 'Fresher (0–1 yr)'
                            WHEN min_experience >= 3 OR max_experience >= 4 THEN 'Senior (3–5+ yrs)'
                            WHEN min_experience >= 1 OR max_experience > 1 THEN 'Mid-Level (1–3 yrs)'
                            ELSE 'Flexible / Unspecified'
                        END AS exp_tier,
                        COUNT(*) AS count
                    FROM posts
                    WHERE created_at >= %s::date
                    GROUP BY 1
                    ORDER BY count DESC;
                """, (cutoff_date,))
            else:
                cur.execute("""
                    SELECT 
                        CASE 
                            WHEN is_fresher = TRUE OR (max_experience IS NOT NULL AND max_experience <= 1) THEN 'Fresher (0–1 yr)'
                            WHEN min_experience >= 3 OR max_experience >= 4 THEN 'Senior (3–5+ yrs)'
                            WHEN min_experience >= 1 OR max_experience > 1 THEN 'Mid-Level (1–3 yrs)'
                            ELSE 'Flexible / Unspecified'
                        END AS exp_tier,
                        COUNT(*) AS count
                    FROM posts
                    WHERE created_at >= %s::date
                    GROUP BY 1
                    ORDER BY count DESC;
                """)
            experience_breakdown = [dict(r) for r in cur.fetchall()]

            # 8. Top Job Locations Breakdown
            loc_where = "WHERE location IS NOT NULL AND TRIM(location) != ''"
            loc_params = ()
            if cutoff_date:
                loc_where += " AND created_at >= %s::date"
                loc_params = (cutoff_date,)

            cur.execute(f"""
                SELECT 
                    CASE 
                        WHEN location ILIKE '%%remote%%' THEN 'Remote'
                        WHEN location ILIKE '%%bengaluru%%' OR location ILIKE '%%bangalore%%' THEN 'Bengaluru'
                        WHEN location ILIKE '%%kochi%%' OR location ILIKE '%%cochin%%' THEN 'Kochi'
                        WHEN location ILIKE '%%hyderabad%%' THEN 'Hyderabad'
                        WHEN location ILIKE '%%chennai%%' THEN 'Chennai'
                        WHEN location ILIKE '%%dubai%%' THEN 'Dubai'
                        WHEN location ILIKE '%%pune%%' THEN 'Pune'
                        WHEN location ILIKE '%%mumbai%%' THEN 'Mumbai'
                        WHEN location ILIKE '%%delhi%%' OR location ILIKE '%%noida%%' OR location ILIKE '%%gurgaon%%' OR location ILIKE '%%gurugram%%' THEN 'Delhi / NCR'
                        WHEN location ILIKE '%%trivandrum%%' OR location ILIKE '%%thiruvananthapuram%%' THEN 'Trivandrum'
                        ELSE TRIM(location)
                    END AS location,
                    COUNT(*) AS count
                FROM posts
                {loc_where}
                GROUP BY 1
                ORDER BY count DESC
                LIMIT 8;
            """, loc_params)
            top_locations = [dict(r) for r in cur.fetchall()]

            return {
                "timeframe_days": effective_days,
                "summary": {
                    "total_scraped": total_scraped,
                    "with_emails": with_emails,
                    "total_sent": total_sent,
                    "total_drafted": total_drafted,
                    "total_rejected": total_rejected,
                    "potential_spam_total": kpi_row.get("potential_spam_total") or 0,
                    "pending_review": kpi_row.get("pending_review") or 0,
                    "email_rate_pct": email_rate,
                    "sent_conversion_pct": sent_conversion,
                    "easy_apply_total": kpi_row.get("easy_apply_total") or 0,
                    "easy_apply_applied": kpi_row.get("easy_apply_applied") or 0,
                    "easy_apply_screened": kpi_row.get("easy_apply_screened") or 0,
                    "easy_apply_ready": kpi_row.get("easy_apply_ready") or 0,
                    "indeed_total": kpi_row.get("indeed_total") or 0,
                    "indeed_applied": kpi_row.get("indeed_applied") or 0,
                    "indeed_screened": kpi_row.get("indeed_screened") or 0,
                    "indeed_ready": kpi_row.get("indeed_ready") or 0,
                    "indeed_emails_harvested": kpi_row.get("indeed_emails_harvested") or 0,
                    "question_bank_total": total_questions,
                    "question_bank_answered": answered_questions,
                    "question_bank_pending": pending_questions,
                },
                "timeline_applied": timeline_applied,
                "timeline_scraped": timeline_scraped,
                "status_breakdown": status_breakdown,
                "source_breakdown": source_breakdown,
                "rejection_reasons": rejection_reasons,
                "experience_breakdown": experience_breakdown,
                "top_locations": top_locations,
            }


__all__ = [
    "get_rejection_reasons_with_counts",
    "get_distinct_rejection_reasons",
    "get_distinct_locations",
    "get_stats",
    "get_analytics_summary",
]
