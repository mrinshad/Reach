-- 0001_baseline.sql
-- Baseline schema for Reach (posts, settings, activity_logs, screening_questions, dismissed_roles)

-- 1. Posts Table
CREATE TABLE IF NOT EXISTS posts (
    id VARCHAR(64) PRIMARY KEY,
    post_url TEXT UNIQUE,
    author_name VARCHAR(256) NOT NULL,
    author_headline TEXT,
    author_profile VARCHAR(512),
    posted_date_raw VARCHAR(64),
    full_text TEXT NOT NULL,
    contact_emails TEXT[] DEFAULT '{}',
    external_links TEXT[] DEFAULT '{}',
    min_experience REAL,
    max_experience REAL,
    raw_experience TEXT,
    seniority_level VARCHAR(64),
    is_fresher BOOLEAN DEFAULT FALSE,
    category VARCHAR(64) DEFAULT 'EMAIL_OUTREACH',
    status VARCHAR(64) DEFAULT 'DISCOVERED',
    generated_subject TEXT,
    generated_body TEXT,
    approved_at TIMESTAMP,
    sent_at TIMESTAMP,
    rejection_reason TEXT,
    is_potential_spam BOOLEAN DEFAULT FALSE,
    potential_spam_reason TEXT,
    location VARCHAR(128),
    is_dismissed BOOLEAN DEFAULT FALSE,
    platform_job_id VARCHAR(128),
    contact_phones TEXT[] DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_posts_category ON posts(category);
CREATE INDEX IF NOT EXISTS idx_posts_status ON posts(status);
CREATE INDEX IF NOT EXISTS idx_posts_exp ON posts(min_experience, max_experience);
CREATE INDEX IF NOT EXISTS idx_posts_status_created ON posts(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_created_at ON posts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_location ON posts(location);
CREATE INDEX IF NOT EXISTS idx_posts_is_dismissed ON posts(is_dismissed);
CREATE INDEX IF NOT EXISTS idx_posts_platform_job_id ON posts(platform_job_id);
CREATE INDEX IF NOT EXISTS idx_posts_contact_phones ON posts USING GIN (contact_phones);

-- 2. Settings Table
CREATE TABLE IF NOT EXISTS settings (
    key VARCHAR(128) PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. Activity Logs Table
CREATE TABLE IF NOT EXISTS activity_logs (
    id VARCHAR(64) PRIMARY KEY,
    task_type VARCHAR(64) NOT NULL,
    task_name VARCHAR(256) NOT NULL,
    short_name VARCHAR(128),
    parameters JSONB DEFAULT '{}',
    status VARCHAR(32) NOT NULL DEFAULT 'running',
    result_summary TEXT,
    crawl_stats JSONB DEFAULT '{}',
    logs TEXT[] DEFAULT '{}',
    total_items INT DEFAULT 0,
    completed_items INT DEFAULT 0,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP WITH TIME ZONE,
    duration_seconds REAL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_created_at ON activity_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_type ON activity_logs(task_type);
CREATE INDEX IF NOT EXISTS idx_activity_logs_status ON activity_logs(status);

-- 4. Screening Questions Table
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

-- 5. Dismissed Roles Table
CREATE TABLE IF NOT EXISTS dismissed_roles (
    id VARCHAR(64) PRIMARY KEY,
    role_title TEXT NOT NULL,
    normalized_title VARCHAR(256) UNIQUE NOT NULL,
    source VARCHAR(64) NOT NULL DEFAULT 'LinkedIn Posts',
    reason TEXT,
    occurrences INT DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_dismissed_roles_norm ON dismissed_roles(normalized_title);
CREATE INDEX IF NOT EXISTS idx_dismissed_roles_title ON dismissed_roles(role_title);
CREATE INDEX IF NOT EXISTS idx_dismissed_roles_source ON dismissed_roles(source);
CREATE INDEX IF NOT EXISTS idx_dismissed_roles_updated_at ON dismissed_roles(updated_at DESC);
