-- 0002_expand_jobs_table.sql
-- Add source, route, stage columns to posts table and backfill from category and status

ALTER TABLE posts ADD COLUMN IF NOT EXISTS source VARCHAR(64);
ALTER TABLE posts ADD COLUMN IF NOT EXISTS route VARCHAR(64);
ALTER TABLE posts ADD COLUMN IF NOT EXISTS stage VARCHAR(64);

CREATE INDEX IF NOT EXISTS idx_posts_source ON posts(source);
CREATE INDEX IF NOT EXISTS idx_posts_route ON posts(route);
CREATE INDEX IF NOT EXISTS idx_posts_stage ON posts(stage);

-- 1. Fill stage from status
UPDATE posts SET stage = 'new' WHERE status IN ('DISCOVERED', 'SELECTED', 'GENERATING_EMAIL');
UPDATE posts SET stage = 'drafted' WHERE status = 'EMAIL_GENERATED';
UPDATE posts SET stage = 'needs_answers' WHERE status = 'REQUIRES_QUESTIONNAIRE';
UPDATE posts SET stage = 'sent' WHERE status = 'SENT';
UPDATE posts SET stage = 'applied' WHERE status = 'APPLIED';
UPDATE posts SET stage = 'external' WHERE status = 'NOT_FOUND';
UPDATE posts SET stage = 'dismissed' WHERE status = 'REJECTED';

-- 2. Fill route from category
UPDATE posts SET route = 'easy_apply' WHERE category = 'EASY_APPLY';
UPDATE posts SET route = 'indeed_apply' WHERE category = 'INDEED_APPLY';
UPDATE posts SET route = 'portal' WHERE category = 'DRAFT_PORTAL';
UPDATE posts SET route = 'email' WHERE category = 'EMAIL_OUTREACH';
UPDATE posts SET route = 'portal' WHERE route IS NULL;

-- 3. Fill source from post_url and category
UPDATE posts SET source = 'indeed' WHERE category = 'INDEED_APPLY' OR post_url ILIKE '%indeed.com%';
UPDATE posts SET source = 'linkedin_jobs' WHERE (category = 'EASY_APPLY' OR post_url ILIKE '%linkedin.com/jobs%') AND source IS NULL;
UPDATE posts SET source = 'infopark' WHERE post_url ILIKE '%infopark.in%' AND source IS NULL;
UPDATE posts SET source = 'manual' WHERE post_url LIKE 'manual://%' AND source IS NULL;
UPDATE posts SET source = 'direct' WHERE post_url LIKE 'direct://%' AND source IS NULL;
UPDATE posts SET source = 'linkedin_posts' WHERE (category = 'EMAIL_OUTREACH' OR post_url ILIKE '%linkedin.com/feed%' OR post_url ILIKE '%linkedin.com/posts%') AND source IS NULL;
UPDATE posts SET source = 'linkedin_posts' WHERE source IS NULL;
