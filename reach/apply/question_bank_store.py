"""
PostgreSQL Question & Answer Bank Store.
Manages schema seeding, tombstone tracking, normalized key deduplication,
multi-tier answer lookup, CRUD operations, and deletion hygiene for screening_questions.
"""

import hashlib
import json
import re
from contextlib import nullcontext
from typing import Dict, Any, List, Optional, Tuple

from reach.core.config import DEFAULT_DB_URL, get_setting
from reach.core.db import get_connection
from reach.apply.question_bank_defaults import STANDARD_BASIC_QUESTIONS

TOMBSTONE_SETTING_KEY = "deleted_screening_questions"


def normalize_question_key(text: str) -> str:
    """Produce a deterministic, lowercase alphanumeric slug for deduplication."""
    cleaned = (text or "").strip().lower()
    if any(ext in cleaned for ext in [".pdf", ".docx", ".doc", ".rtf", ".odt"]):
        return ""
    cleaned = re.sub(r'[^a-z0-9]', '', cleaned)
    return cleaned[:255]


def infer_question_category(question_text: str) -> str:
    """Categorize a question based on keywords in its text."""
    low = (question_text or "").lower()
    if any(k in low for k in ["ctc", "salary", "lpa", "compensation", "inr", "usd", "hourly", "rate", "in-hand"]):
        return "compensation"
    if any(k in low for k in ["notice", "days", "immediate", "joiner", "months"]):
        return "notice"
    if any(k in low for k in ["phone", "mobile", "email", "city", "location", "address", "country", "postal", "middle name"]):
        return "contact"
    if any(k in low for k in ["year", "experience", "python", "react", "sql", "fastapi", "typescript", "llm", "ai", "javascript", "full-stack", "data", "engineering", "mentor"]):
        return "experience"
    return "profile"


def get_deleted_question_keys(conn=None) -> set:
    """Retrieve set of soft-deleted question keys from screening_questions table."""
    keys = set()
    ctx = nullcontext(conn) if conn is not None else get_connection()
    try:
        with ctx as c:
            with c.cursor() as cur:
                cur.execute("SELECT question_key, id FROM screening_questions WHERE status = 'DELETED';")
                for row in cur.fetchall():
                    if row[0]:
                        keys.add(row[0])
                    if row[1]:
                        keys.add(row[1])
    except Exception:
        pass

    if not keys:
        raw = get_setting(TOMBSTONE_SETTING_KEY, "[]")
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                keys.update(data)
        except Exception:
            pass
    return keys


def add_to_deleted_question_keys(keys: List[str]):
    """Mark question keys as DELETED in screening_questions table to prevent resurrection."""
    for k in keys:
        if not k:
            continue
        ks = str(k).strip()
        norm = normalize_question_key(ks)
        if not norm:
            continue
        qid = f"q_{hashlib.sha256(norm.encode()).hexdigest()[:20]}"
        try:
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO screening_questions (
                            id, question_key, question_text, category, answer,
                            is_standard, default_placeholder, occurrences, sample_jobs, options, status, updated_at
                        ) VALUES (%s, %s, %s, 'profile', NULL, FALSE, 'Enter your answer...', 1, ARRAY['Dismissed / Deleted Screening Question'], '{}', 'DELETED', CURRENT_TIMESTAMP)
                        ON CONFLICT (question_key) DO UPDATE SET
                            status = 'DELETED',
                            answer = NULL,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE screening_questions.status != 'ANSWERED';
                    """, (qid, norm, ks))
                conn.commit()
        except Exception:
            pass


def remove_from_deleted_question_keys(keys: List[str]):
    """Restore keys from DELETED status when user explicitly creates/re-adds question."""
    norm_keys = [normalize_question_key(str(k).strip()) for k in keys if k and normalize_question_key(str(k).strip())]
    if not norm_keys:
        return
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE screening_questions
                    SET status = 'PENDING', updated_at = CURRENT_TIMESTAMP
                    WHERE question_key = ANY(%s) AND status = 'DELETED';
                """, (norm_keys,))
            conn.commit()
    except Exception:
        pass


def init_question_bank(db_url: str = DEFAULT_DB_URL):
    """
    Ensure screening_questions schema exists, seed standard profile questions,
    migrate any legacy answers, and backfill historical questions from posts.
    """
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS screening_questions (
                    id VARCHAR(64) PRIMARY KEY,
                    question_key VARCHAR(512) UNIQUE NOT NULL,
                    question_text TEXT NOT NULL,
                    category VARCHAR(64) DEFAULT 'profile',
                    answer TEXT,
                    is_standard BOOLEAN DEFAULT FALSE,
                    default_placeholder TEXT,
                    occurrences INT DEFAULT 1,
                    sample_jobs TEXT[] DEFAULT '{}',
                    options TEXT[] DEFAULT '{}',
                    status VARCHAR(32) DEFAULT 'PENDING',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_screening_questions_key ON screening_questions(question_key);
                CREATE INDEX IF NOT EXISTS idx_screening_questions_status ON screening_questions(status);
                ALTER TABLE screening_questions ADD COLUMN IF NOT EXISTS options TEXT[] DEFAULT '{}';
                ALTER TABLE screening_questions ALTER COLUMN question_key TYPE VARCHAR(512);
            """)
            conn.commit()

            legacy_answers: Dict[str, Any] = {}
            try:
                cur.execute("SELECT value FROM settings WHERE key = 'screening_question_bank';")
                row = cur.fetchone()
                if row and row[0]:
                    parsed = json.loads(row[0])
                    if isinstance(parsed, dict):
                        legacy_answers = parsed
            except Exception:
                pass

            deleted_keys = get_deleted_question_keys(conn)

            for std in STANDARD_BASIC_QUESTIONS:
                norm_key = normalize_question_key(std["question"])
                if std["id"] in deleted_keys or norm_key in deleted_keys:
                    continue
                std_ans = std.get("answer", "")
                ans = (legacy_answers.get(std["id"]) or legacy_answers.get(norm_key) or std_ans or "").strip()
                status = "ANSWERED" if (ans or ans == "__EMPTY__") else "PENDING"
                cur.execute("""
                    INSERT INTO screening_questions (
                        id, question_key, question_text, category, answer,
                        is_standard, default_placeholder, occurrences, sample_jobs, options, status, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, TRUE, %s, 1, ARRAY['Standard Candidate Profile Question'], %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (question_key) DO UPDATE SET
                        is_standard = TRUE,
                        default_placeholder = EXCLUDED.default_placeholder,
                        options = CASE
                            WHEN array_length(EXCLUDED.options, 1) > 0 AND (screening_questions.options IS NULL OR array_length(screening_questions.options, 1) = 0)
                            THEN EXCLUDED.options
                            ELSE screening_questions.options
                        END,
                        answer = CASE
                            WHEN (screening_questions.answer IS NULL OR screening_questions.answer = '')
                                 AND EXCLUDED.answer != '' THEN EXCLUDED.answer
                            ELSE screening_questions.answer
                        END,
                        status = CASE
                            WHEN (screening_questions.answer IS NOT NULL AND screening_questions.answer != '')
                                 OR (EXCLUDED.answer IS NOT NULL AND EXCLUDED.answer != '') THEN 'ANSWERED'
                            ELSE 'PENDING'
                        END;
                """, (std["id"], norm_key, std["question"], std["category"], ans, std.get("default_placeholder", ""), std.get("options", []), status))

            for k, v in legacy_answers.items():
                if not v or not str(v).strip():
                    continue
                val = str(v).strip()
                norm_key = normalize_question_key(k)
                if not norm_key or norm_key in deleted_keys or k in deleted_keys:
                    continue
                cur.execute("""
                    UPDATE screening_questions
                    SET answer = %s, status = 'ANSWERED', updated_at = CURRENT_TIMESTAMP
                    WHERE (question_key = %s OR id = %s) AND status != 'ANSWERED';
                """, (val, norm_key, k))

            cur.execute("""
                SELECT author_headline, author_name, rejection_reason
                FROM posts
                WHERE status = 'REQUIRES_QUESTIONNAIRE' AND rejection_reason IS NOT NULL;
            """)
            screened_posts = cur.fetchall()
            ignored_generic = {
                "requires screening questions",
                "multi-step questionnaire (saved for screening)",
                "multi-step form required manual input",
                "exceeded step limit, saved for screening",
            }
            for headline, company, reason in screened_posts:
                if not reason:
                    continue
                raw = reason.strip()
                if raw.lower().startswith("questions:"):
                    raw = raw[len("questions:"):].strip()
                job_label = f"{headline or 'Job'} @ {company or 'Company'}"
                for p in [pt.strip() for pt in raw.split(";") if pt.strip()]:
                    cleaned = p.rstrip("*").strip()
                    if not cleaned or len(cleaned) < 3 or cleaned.lower() in ignored_generic:
                        continue
                    norm_key = normalize_question_key(cleaned)
                    if not norm_key or norm_key in deleted_keys:
                        continue
                    ans = str(legacy_answers.get(norm_key, "")).strip()
                    status = "ANSWERED" if (ans or ans == "__EMPTY__") else "PENDING"
                    qid = f"q_{hashlib.sha256(norm_key.encode()).hexdigest()[:20]}"
                    cat = infer_question_category(cleaned)
                    cur.execute("""
                        INSERT INTO screening_questions (
                            id, question_key, question_text, category, answer,
                            is_standard, default_placeholder, occurrences, sample_jobs, options, status, updated_at
                        ) VALUES (%s, %s, %s, %s, %s, FALSE, 'Enter your answer...', 1, ARRAY[%s], '{}', %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (question_key) DO UPDATE SET
                            occurrences = screening_questions.occurrences + 1,
                            sample_jobs = CASE
                                WHEN NOT (%s = ANY(screening_questions.sample_jobs)) AND array_length(screening_questions.sample_jobs, 1) < 5
                                THEN array_append(screening_questions.sample_jobs, %s)
                                ELSE screening_questions.sample_jobs
                            END;
                    """, (qid, norm_key, cleaned, cat, ans, job_label, status, job_label, job_label))
            conn.commit()


def upsert_screening_question(
    question_text: str,
    category: Optional[str] = None,
    answer: Optional[str] = None,
    is_standard: bool = False,
    default_placeholder: Optional[str] = None,
    sample_job: Optional[str] = None,
    options: Optional[List[str]] = None,
    status: Optional[str] = None,
    conn=None,
) -> Dict[str, Any]:
    """Insert or update a screening question. Protects existing ANSWERED rows when status != 'ANSWERED'."""
    cleaned = (question_text or "").rstrip("*").strip()
    norm_key = normalize_question_key(cleaned)
    if not norm_key:
        return {}

    cat = category or infer_question_category(cleaned)
    ans = (answer or "").strip() if answer is not None else ""
    is_empty_spec = (ans == "__EMPTY__")
    final_status = status or ("ANSWERED" if (ans or is_empty_spec) else "PENDING")
    qid = f"q_{hashlib.sha256(norm_key.encode()).hexdigest()[:20]}"
    placeholder = default_placeholder or ("(Intentionally left blank / N/A)" if is_empty_spec else "Enter your answer...")
    jobs_array = [sample_job] if sample_job else ["Direct Application Flow"]
    clean_options = [str(opt).strip() for opt in (options or []) if opt and str(opt).strip()]

    if final_status == "ANSWERED":
        remove_from_deleted_question_keys([norm_key, qid, cleaned])

    ctx = nullcontext(conn) if conn is not None else get_connection()
    with ctx as c:
        with c.cursor() as cur:
            if final_status == "ANSWERED":
                cur.execute("""
                    INSERT INTO screening_questions (
                        id, question_key, question_text, category, answer,
                        is_standard, default_placeholder, occurrences, sample_jobs, options, status, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (question_key) DO UPDATE SET
                        answer = EXCLUDED.answer,
                        status = 'ANSWERED',
                        options = CASE
                            WHEN array_length(EXCLUDED.options, 1) > 0 THEN EXCLUDED.options
                            ELSE screening_questions.options
                        END,
                        occurrences = screening_questions.occurrences + 1,
                        sample_jobs = CASE
                            WHEN %s IS NOT NULL AND NOT (%s = ANY(screening_questions.sample_jobs)) AND array_length(screening_questions.sample_jobs, 1) < 5
                            THEN array_append(screening_questions.sample_jobs, %s)
                            ELSE screening_questions.sample_jobs
                        END,
                        updated_at = CURRENT_TIMESTAMP
                    RETURNING id, question_key, question_text, category, answer, is_standard, occurrences, sample_jobs, options, status;
                """, (qid, norm_key, cleaned, cat, ans, is_standard, placeholder, jobs_array, clean_options, final_status, sample_job, sample_job, sample_job))
            else:
                cur.execute("""
                    INSERT INTO screening_questions (
                        id, question_key, question_text, category, answer,
                        is_standard, default_placeholder, occurrences, sample_jobs, options, status, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, 1, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT (question_key) DO UPDATE SET
                        status = CASE
                            WHEN screening_questions.status = 'ANSWERED' THEN 'ANSWERED'
                            WHEN screening_questions.status = 'AI_SUGGESTED' AND EXCLUDED.status = 'PENDING' THEN 'AI_SUGGESTED'
                            ELSE EXCLUDED.status
                        END,
                        answer = CASE
                            WHEN screening_questions.status = 'ANSWERED' THEN screening_questions.answer
                            ELSE COALESCE(EXCLUDED.answer, screening_questions.answer)
                        END,
                        options = CASE
                            WHEN array_length(EXCLUDED.options, 1) > 0 THEN EXCLUDED.options
                            ELSE screening_questions.options
                        END,
                        occurrences = screening_questions.occurrences + 1,
                        sample_jobs = CASE
                            WHEN %s IS NOT NULL AND NOT (%s = ANY(screening_questions.sample_jobs)) AND array_length(screening_questions.sample_jobs, 1) < 5
                            THEN array_append(screening_questions.sample_jobs, %s)
                            ELSE screening_questions.sample_jobs
                        END,
                        updated_at = CURRENT_TIMESTAMP
                    RETURNING id, question_key, question_text, category, answer, is_standard, occurrences, sample_jobs, options, status;
                """, (qid, norm_key, cleaned, cat, (ans or None), is_standard, placeholder, jobs_array, clean_options, final_status, sample_job, sample_job, sample_job))
            row = cur.fetchone()
        c.commit()
        if row:
            return {
                "id": row[0],
                "key": row[1],
                "question": row[2],
                "category": row[3],
                "answer": row[4] or "",
                "is_standard": row[5],
                "occurrences": row[6],
                "sample_jobs": row[7] or [],
                "options": list(row[8]) if row[8] else [],
                "status": row[9],
            }
        return {}


def save_screening_answers(answers: Dict[str, str]) -> Dict[str, Any]:
    """Persist user answers into PostgreSQL screening_questions table."""
    if not isinstance(answers, dict):
        return {"saved_count": 0, "total_saved": 0}

    with get_connection() as conn:
        with conn.cursor() as cur:
            saved_count = 0
            for key, val in answers.items():
                if key is None:
                    continue
                k_clean = str(key).strip()
                norm_key = normalize_question_key(k_clean)
                ans_raw = str(val).strip() if val is not None else ""
                is_empty_spec = (ans_raw == "__EMPTY__")
                status = "ANSWERED" if (ans_raw != "" or is_empty_spec) else "PENDING"

                remove_from_deleted_question_keys([norm_key, k_clean])

                cur.execute("""
                    UPDATE screening_questions
                    SET answer = %s, status = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE question_key = %s OR id = %s;
                """, (ans_raw, status, norm_key, k_clean))

                if cur.rowcount > 0:
                    saved_count += 1
                elif ans_raw or is_empty_spec:
                    upsert_screening_question(question_text=k_clean, answer=ans_raw, status="ANSWERED", conn=conn)
                    saved_count += 1

            conn.commit()
            cur.execute("""
                SELECT
                    COUNT(CASE WHEN status != 'DELETED' THEN 1 END),
                    COUNT(CASE WHEN status = 'ANSWERED' THEN 1 END),
                    COUNT(CASE WHEN status = 'AI_SUGGESTED' THEN 1 END),
                    COUNT(CASE WHEN status = 'PENDING' THEN 1 END)
                FROM screening_questions;
            """)
            stat_row = cur.fetchone() or (0, 0, 0, 0)

    return {
        "saved_count": saved_count,
        "total_count": stat_row[0],
        "answered_count": stat_row[1],
        "ai_suggested_count": stat_row[2],
        "pending_count": stat_row[3],
    }


def get_aggregated_question_bank(
    category: Optional[str] = None,
    search: Optional[str] = None,
    status: Optional[str] = None,
    sort_by: Optional[str] = None,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Retrieve all screening questions from PostgreSQL with optional filters and sorting."""
    order_clause = "ORDER BY is_standard DESC, occurrences DESC, question_text ASC"
    if sort_by and isinstance(sort_by, str):
        sb = sort_by.lower().strip()
        if sb in ("recent", "updated"):
            order_clause = "ORDER BY updated_at DESC, occurrences DESC"
        elif sb in ("alpha", "alphabetical", "title"):
            order_clause = "ORDER BY question_text ASC"
        elif sb in ("occurrences", "popular", "frequent"):
            order_clause = "ORDER BY occurrences DESC, question_text ASC"
        elif sb in ("standard", "std"):
            order_clause = "ORDER BY is_standard DESC, question_text ASC"
        elif sb in ("status", "pending_first"):
            order_clause = "ORDER BY (CASE WHEN status = 'ANSWERED' THEN 1 ELSE 0 END) ASC, occurrences DESC"

    where_parts = ["status != 'DELETED'"]
    params: List[Any] = []
    if from_date and str(from_date).strip():
        clean_from = str(from_date).strip()
        where_parts.append("(DATE(updated_at) >= %s::date OR DATE(created_at) >= %s::date)")
        params.extend([clean_from, clean_from])
    if to_date and str(to_date).strip():
        clean_to = str(to_date).strip()
        where_parts.append("(DATE(updated_at) <= %s::date OR DATE(created_at) <= %s::date)")
        params.extend([clean_to, clean_to])

    where_sql = f"WHERE {' AND '.join(where_parts)}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT id, question_key, question_text, category, answer,
                       is_standard, default_placeholder, occurrences, sample_jobs, status, updated_at, options
                FROM screening_questions
                {where_sql}
                {order_clause};
            """, tuple(params))
            rows = cur.fetchall()

    questions = []
    total_count = len(rows)
    answered_count = ai_suggested_count = unreasonable_count = pending_count = 0

    for r in rows:
        ans = (r[4] or "").strip()
        status_val = (r[9] or "PENDING").upper()
        opts = list(r[11]) if (len(r) > 11 and r[11]) else []

        if status_val == "PENDING" and (ans != "" or ans == "__EMPTY__"):
            status_val = "ANSWERED"

        if status_val == "ANSWERED":
            answered_count += 1
        elif status_val == "AI_SUGGESTED":
            ai_suggested_count += 1
        elif status_val == "UNREASONABLE":
            unreasonable_count += 1
        else:
            pending_count += 1

        q_item = {
            "id": r[0],
            "key": r[1],
            "question": r[2],
            "category": r[3] or "profile",
            "answer": ans,
            "is_standard": bool(r[5]),
            "default_placeholder": r[6] or "Enter your answer...",
            "occurrences": r[7] or 1,
            "sample_jobs": r[8] or [],
            "status": status_val,
            "updated_at": r[10].isoformat() if r[10] else None,
            "options": opts,
        }

        if status and isinstance(status, str):
            stat_low = status.lower().strip()
            if stat_low in ("pending", "unanswered") and status_val != "PENDING":
                continue
            if stat_low in ("answered", "completed") and status_val != "ANSWERED":
                continue
            if stat_low in ("ai_suggested", "suggested", "ai") and status_val != "AI_SUGGESTED":
                continue
            if stat_low in ("unreasonable", "wtf") and status_val != "UNREASONABLE":
                continue

        if category and isinstance(category, str):
            cat_low = category.lower().strip()
            if cat_low in ("unanswered", "pending") and status_val == "ANSWERED":
                continue
            if cat_low not in ("all", "unanswered", "pending") and q_item["category"] != cat_low:
                continue

        if search and isinstance(search, str):
            s_low = search.lower().strip()
            if not (
                s_low in q_item["question"].lower()
                or s_low in q_item["answer"].lower()
                or s_low in q_item["category"].lower()
                or any(s_low in str(j).lower() for j in q_item["sample_jobs"])
                or any(s_low in str(o).lower() for o in opts)
            ):
                continue

        questions.append(q_item)

    return {
        "total_count": total_count,
        "answered_count": answered_count,
        "ai_suggested_count": ai_suggested_count,
        "unreasonable_count": unreasonable_count,
        "pending_count": pending_count,
        "questions": questions,
    }


def get_unanswered_screening_questions_count() -> int:
    """Return count of screening questions currently missing answers in DB."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*)
                FROM screening_questions
                WHERE status = 'PENDING' AND (answer IS NULL OR (answer = '' AND status != 'ANSWERED'));
            """)
            row = cur.fetchone()
    return int(row[0]) if row else 0


ALIAS_KEYWORDS: List[Tuple[str, List[str], List[str]]] = [
    ("std_phone", ["phone", "mobile", "contact number"], []),
    ("std_email", ["email"], ["send", "subject"]),
    ("std_location", ["city", "current location", "present location", "residing in"], ["relocat"]),
    ("std_current_ctc", ["current ctc", "current salary", "fixed ctc", "fix ctc", "in-hand salary", "current compensation"], []),
    ("std_expected_ctc", ["expected ctc", "expected salary", "desired compensation", "expectation fix ctc", "ectc"], []),
    ("std_notice_period", ["notice period", "notice days", "days left in your notice", "how many days is your notice", "joining time"], []),
    ("std_experience_total", ["total years", "total experience", "overall experience", "years of professional experience"], []),
    ("std_experience_fullstack", ["full stack", "fullstack", "web development"], []),
    ("std_experience_react", ["react", "next.js", "nextjs", "typescript"], []),
    ("std_experience_backend", ["python", "node", "fastapi", "django", "backend"], []),
    ("std_english", ["english"], []),
    ("std_work_mode", ["remote", "hybrid", "on-site", "work from home", "wfh"], []),
]


def _row_to_qdict(row) -> Dict[str, Any]:
    return {
        "id": row[0],
        "key": row[1],
        "question": row[2],
        "category": row[3],
        "answer": (row[4] or "").strip(),
        "is_standard": row[5],
        "status": row[6],
        "options": list(row[7]) if (len(row) > 7 and row[7]) else [],
    }


def lookup_answer_for_question(question_text: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """
    Multi-tier DB-first lookup:
    1. Exact normalized alphanumeric key match (returns None + dict if exact row exists but is not ANSWERED).
    2. Smart aliases mapped to standard profile questions.
    3. Substring containment match against already ANSWERED questions.
    """
    if not question_text:
        return None, None
    cleaned = question_text.strip().rstrip("*")
    norm_key = normalize_question_key(cleaned)
    if not norm_key:
        return None, None

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, question_key, question_text, category, answer, is_standard, status, options
                FROM screening_questions
                WHERE question_key = %s;
            """, (norm_key,))
            row = cur.fetchone()
            if row:
                qdict = _row_to_qdict(row)
                return (qdict["answer"], qdict) if row[6] == "ANSWERED" else (None, qdict)

            cur.execute("""
                SELECT id, question_key, question_text, category, answer, is_standard, status, options
                FROM screening_questions
                WHERE status = 'ANSWERED';
            """)
            answered_pool = cur.fetchall()

    answers_by_id = {r[0]: ((r[4] or "").strip(), r) for r in answered_pool}
    answers_by_key = {r[1]: ((r[4] or "").strip(), r) for r in answered_pool}
    q_low = cleaned.lower()

    if "middle name" in q_low or q_low in ("middle_name", "middlename"):
        ans = answers_by_id.get("std_middle_name", ("__EMPTY__", None))[0]
        return ans, {"id": "std_middle_name", "answer": ans, "status": "ANSWERED"}

    for target_id, pos_keys, neg_keys in ALIAS_KEYWORDS:
        if any(k in q_low for k in pos_keys) and not any(nk in q_low for nk in neg_keys):
            ans = answers_by_id.get(target_id, ("", None))[0]
            if not ans:
                ans = answers_by_key.get(normalize_question_key(target_id), ("", None))[0]
            if ans:
                return ans, {"id": target_id, "answer": ans, "status": "ANSWERED"}

    for r in answered_pool:
        known_q = r[2].lower()
        if (len(known_q) > 10 and known_q in q_low) or (len(q_low) > 10 and q_low in known_q):
            qdict = _row_to_qdict(r)
            return qdict["answer"], qdict

    return None, None


def _strip_deleted_questions_from_posts(cur, target_set: set):
    """Remove deleted question snippets from historical REQUIRES_QUESTIONNAIRE post rejection_reason fields."""
    try:
        cur.execute("""
            SELECT id, rejection_reason FROM posts
            WHERE status = 'REQUIRES_QUESTIONNAIRE' AND rejection_reason IS NOT NULL;
        """)
        for pid, r_reason in cur.fetchall():
            if not r_reason:
                continue
            raw_txt = r_reason.strip()
            has_prefix = raw_txt.lower().startswith("questions:")
            content = raw_txt[len("questions:"):].strip() if has_prefix else raw_txt
            new_parts = []
            changed = False
            for p in [pt.strip() for pt in content.split(";") if pt.strip()]:
                if p.lower() in target_set or normalize_question_key(p).lower() in target_set:
                    changed = True
                else:
                    new_parts.append(p)
            if changed:
                new_reason = f"Questions: {'; '.join(new_parts)}" if new_parts else "Screening requirements dismissed"
                cur.execute("UPDATE posts SET rejection_reason = %s WHERE id = %s;", (new_reason, pid))
    except Exception:
        pass


def delete_screening_question(key_or_id: str) -> bool:
    """Soft-delete a screening question by id or normalized question_key."""
    if not key_or_id:
        return False
    k_clean = str(key_or_id).strip()
    norm_key = normalize_question_key(k_clean)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT question_text FROM screening_questions WHERE id = %s OR question_key = %s;", (k_clean, norm_key))
            q_row = cur.fetchone()
            q_text = q_row[0] if q_row else None

            cur.execute("""
                UPDATE screening_questions
                SET status = 'DELETED', answer = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s OR question_key = %s;
            """, (k_clean, norm_key))
            deleted = cur.rowcount > 0

            if deleted:
                targets = {k_clean.lower(), norm_key.lower()}
                if q_text:
                    targets.update({q_text.lower(), normalize_question_key(q_text).lower()})
                _strip_deleted_questions_from_posts(cur, targets)
            conn.commit()
    return deleted


def delete_screening_questions_batch(keys_or_ids: List[str]) -> int:
    """Soft-delete multiple screening questions by ids or keys."""
    if not keys_or_ids:
        return 0
    clean_keys = [str(k).strip() for k in keys_or_ids if k]
    norm_keys = [normalize_question_key(k) for k in clean_keys]
    all_targets = list(set(clean_keys + norm_keys))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT question_text FROM screening_questions WHERE id = ANY(%s) OR question_key = ANY(%s);", (all_targets, all_targets))
            q_texts = [r[0] for r in cur.fetchall() if r[0]]

            cur.execute("""
                UPDATE screening_questions
                SET status = 'DELETED', answer = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE id = ANY(%s) OR question_key = ANY(%s);
            """, (all_targets, all_targets))
            deleted_count = cur.rowcount

            if deleted_count > 0:
                target_set = {t.lower() for t in all_targets + q_texts}
                for q_t in q_texts:
                    target_set.add(normalize_question_key(q_t).lower())
                _strip_deleted_questions_from_posts(cur, target_set)
            conn.commit()
    return deleted_count
