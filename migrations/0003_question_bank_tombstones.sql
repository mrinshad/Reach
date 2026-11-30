-- Migration 0003: Question Bank tombstones to status = 'DELETED' rows
-- Converts settings.deleted_screening_questions JSON array into screening_questions rows with status = 'DELETED'

DO $$
DECLARE
    tombstone_record RECORD;
    clean_k TEXT;
    norm_k TEXT;
    qid TEXT;
BEGIN
    IF EXISTS (SELECT 1 FROM settings WHERE key = 'deleted_screening_questions' AND value IS NOT NULL AND value != '') THEN
        FOR tombstone_record IN
            SELECT val
            FROM json_array_elements_text(
                COALESCE(NULLIF((SELECT value FROM settings WHERE key = 'deleted_screening_questions'), ''), '[]')::json
            ) AS val
        LOOP
            clean_k := trim(tombstone_record.val);
            IF clean_k NOT LIKE '%.pdf%' AND clean_k NOT LIKE '%.docx%' AND clean_k NOT LIKE '%.doc%' THEN
                norm_k := regexp_replace(lower(clean_k), '[^a-z0-9]', '', 'g');
                IF length(norm_k) > 0 THEN
                    qid := 'q_' || substring(md5(norm_k) from 1 for 20);

                    INSERT INTO screening_questions (
                        id, question_key, question_text, category, answer,
                        is_standard, default_placeholder, occurrences, sample_jobs, options, status, updated_at
                    ) VALUES (
                        qid, norm_k, clean_k, 'profile', NULL,
                        FALSE, 'Enter your answer...', 1, ARRAY['Dismissed / Deleted Screening Question'], '{}', 'DELETED', CURRENT_TIMESTAMP
                    )
                    ON CONFLICT (question_key) DO UPDATE SET
                        status = 'DELETED',
                        answer = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE screening_questions.status != 'ANSWERED';
                END IF;
            END IF;
        END LOOP;
    END IF;
END $$;
