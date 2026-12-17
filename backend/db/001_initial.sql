BEGIN;

CREATE TABLE resumes (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     text NOT NULL,
    filename    text NOT NULL,
    parsed      jsonb NOT NULL,
    analysis    jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_resumes_user_id ON resumes (user_id);

CREATE TABLE conversations (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         text NOT NULL,
    resume_id       uuid NOT NULL REFERENCES resumes (id) ON DELETE RESTRICT,
    skills          text[] NOT NULL,
    question_count  integer NOT NULL,
    questions       jsonb NOT NULL,
    title           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT question_count_range CHECK (question_count BETWEEN 1 AND 20)
);
CREATE INDEX idx_conversations_user_id ON conversations (user_id);

CREATE TABLE interview_summaries (
    conversation_id uuid PRIMARY KEY REFERENCES conversations (id) ON DELETE CASCADE,
    user_id         text NOT NULL,
    strengths       jsonb NOT NULL,
    weaknesses      jsonb NOT NULL,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

COMMIT;