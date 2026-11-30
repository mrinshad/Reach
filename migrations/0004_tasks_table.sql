-- Migration 0004: Tasks table migration and activity_logs updatable view
-- Renames activity_logs to tasks, adds runner column, and creates activity_logs view

DO $$
BEGIN
    -- If activity_logs is a regular table, rename it to tasks
    IF EXISTS (
        SELECT 1 FROM information_schema.tables 
        WHERE table_schema = 'public' 
          AND table_name = 'activity_logs' 
          AND table_type = 'BASE TABLE'
    ) THEN
        ALTER TABLE activity_logs RENAME TO tasks;
    END IF;

    -- If tasks doesn't exist at all, create it
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.tables 
        WHERE table_schema = 'public' 
          AND table_name = 'tasks'
    ) THEN
        CREATE TABLE tasks (
            id VARCHAR(64) PRIMARY KEY,
            task_type VARCHAR(64) NOT NULL,
            task_name VARCHAR(128) NOT NULL,
            short_name VARCHAR(64),
            parameters JSONB DEFAULT '{}'::jsonb,
            status VARCHAR(32) NOT NULL DEFAULT 'queued',
            runner VARCHAR(128) DEFAULT NULL,
            result_summary TEXT,
            crawl_stats JSONB DEFAULT '{}'::jsonb,
            logs TEXT[] DEFAULT '{}',
            total_items INT DEFAULT 0,
            completed_items INT DEFAULT 0,
            started_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
            finished_at TIMESTAMP WITH TIME ZONE,
            duration_seconds REAL DEFAULT 0,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        );
    END IF;
END $$;

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS runner VARCHAR(128) DEFAULT NULL;
ALTER TABLE tasks ALTER COLUMN status SET DEFAULT 'queued';

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_runner ON tasks(runner);
CREATE INDEX IF NOT EXISTS idx_tasks_created_at ON tasks(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_type ON tasks(task_type);

CREATE OR REPLACE VIEW activity_logs AS
    SELECT id, task_type, task_name, short_name, parameters, status,
           result_summary, crawl_stats, logs, total_items, completed_items,
           started_at, finished_at, duration_seconds, created_at
    FROM tasks;
