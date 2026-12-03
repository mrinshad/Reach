"""Backward-compatibility shim for reach.apply.question_bank & reach.apply.rate_limit."""

from reach.apply.question_bank import (
    STANDARD_BASIC_QUESTIONS,
    normalize_question_key,
    infer_question_category,
    match_option_to_answer,
    save_screening_answers as db_save_screening_answers,
    get_aggregated_question_bank,
    get_unanswered_screening_questions_count,
    lookup_answer_for_question,
    upsert_screening_question,
    delete_screening_question as db_delete_screening_question,
    delete_screening_questions_batch as db_delete_screening_questions_batch,
    get_stored_answers,
    save_stored_answers,
    delete_question,
    delete_questions_batch,
    create_or_update_question,
    fetch_pending_questions,
    answer_pending_questions,
)
from reach.apply.rate_limit import (
    get_rate_limit_safeguard_status,
    reset_rate_limit_safeguard,
)

__all__ = [
    "STANDARD_BASIC_QUESTIONS",
    "normalize_question_key",
    "infer_question_category",
    "match_option_to_answer",
    "db_save_screening_answers",
    "get_aggregated_question_bank",
    "get_unanswered_screening_questions_count",
    "lookup_answer_for_question",
    "upsert_screening_question",
    "db_delete_screening_question",
    "db_delete_screening_questions_batch",
    "get_stored_answers",
    "save_stored_answers",
    "delete_question",
    "delete_questions_batch",
    "create_or_update_question",
    "fetch_pending_questions",
    "answer_pending_questions",
    "get_rate_limit_safeguard_status",
    "reset_rate_limit_safeguard",
]
