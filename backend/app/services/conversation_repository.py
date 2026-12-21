import json

from sqlalchemy import text

from app.core.database import engine


class ConversationError(Exception):
    pass


def load_resume_for_conversation(
    user_id: str,
    resume_id: str,
    skills: list[str],
) -> tuple[dict, dict]:
    if not skills:
        raise ConversationError("Pick at least one topic.")

    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT parsed, analysis
                FROM resumes
                WHERE id = CAST(:resume_id AS uuid) AND user_id = :user_id
                """
            ),
            {"resume_id": resume_id, "user_id": user_id},
        ).one_or_none()

    if row is None:
        raise ConversationError("Resume not found.")

    resume_skills = set(row.parsed.get("skills") or [])
    for project in row.parsed.get("projects") or []:
        resume_skills.update(project.get("technologies") or [])

    unknown = [skill for skill in skills if skill not in resume_skills]
    if unknown:
        raise ConversationError(f"Topics not in this resume: {', '.join(unknown)}")

    return row.parsed, row.analysis


def insert_conversation(
    user_id: str,
    resume_id: str,
    skills: list[str],
    question_count: int,
    questions: list[dict],
) -> str:
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO conversations
                    (user_id, resume_id, skills, question_count, questions)
                VALUES
                    (:user_id, CAST(:resume_id AS uuid), :skills,
                     :question_count, CAST(:questions AS jsonb))
                RETURNING id
                """
            ),
            {
                "user_id": user_id,
                "resume_id": resume_id,
                "skills": skills,
                "question_count": question_count,
                "questions": json.dumps(questions),
            },
        ).one()
    return str(row.id)


def list_conversations(user_id: str) -> list[dict]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT c.id, c.skills, c.question_count, c.created_at,
                       r.filename,
                       (s.conversation_id IS NOT NULL) AS has_summary
                FROM conversations c
                JOIN resumes r ON r.id = c.resume_id
                LEFT JOIN interview_summaries s ON s.conversation_id = c.id
                WHERE c.user_id = :user_id
                ORDER BY c.created_at DESC
                """
            ),
            {"user_id": user_id},
        ).mappings().all()
    return [dict(row) for row in rows]


def load_conversation(user_id: str, conversation_id: str) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT c.id, c.skills, c.question_count, c.questions,
                       c.created_at, r.filename,
                       (s.conversation_id IS NOT NULL) AS has_summary,
                       s.strengths, s.weaknesses, s.updated_at
                FROM conversations c
                JOIN resumes r ON r.id = c.resume_id
                LEFT JOIN interview_summaries s ON s.conversation_id = c.id
                WHERE c.id = CAST(:conversation_id AS uuid)
                  AND c.user_id = :user_id
                """
            ),
            {"conversation_id": conversation_id, "user_id": user_id},
        ).mappings().one_or_none()
    return dict(row) if row is not None else None


def get_conversation_for_answer(user_id: str, conversation_id: str) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT c.questions, r.parsed,
                       EXISTS (SELECT 1 FROM interview_summaries s WHERE s.conversation_id = c.id) AS has_summary
                FROM conversations c
                JOIN resumes r ON r.id = c.resume_id
                WHERE c.id = CAST(:conversation_id AS uuid)
                  AND c.user_id = :user_id
                """
            ),
            {"conversation_id": conversation_id, "user_id": user_id},
        ).mappings().one_or_none()
    return dict(row) if row is not None else None


def save_answer(
    user_id: str,
    conversation_id: str,
    index: int,
    answer: str,
    evaluation: dict,
) -> bool:
    with engine.begin() as conn:
        result = conn.execute(
            text(
                """
                UPDATE conversations
                SET questions = jsonb_set(
                    jsonb_set(questions, ARRAY[CAST(:index AS text), 'answer'],
                              to_jsonb(CAST(:answer AS text))),
                    ARRAY[CAST(:index AS text), 'evaluation'],
                    CAST(:evaluation AS jsonb))
                WHERE id = CAST(:conversation_id AS uuid)
                  AND user_id = :user_id
                  AND (questions -> :index ->> 'answer') IS NULL
                  AND NOT EXISTS (SELECT 1 FROM interview_summaries s WHERE s.conversation_id = conversations.id)
                """
            ),
            {
                "conversation_id": conversation_id,
                "user_id": user_id,
                "index": index,
                "answer": answer,
                "evaluation": json.dumps(evaluation),
            },
        )
    return result.rowcount == 1


def save_summary(
    user_id: str,
    conversation_id: str,
    strengths: list[str],
    weaknesses: list[str],
) -> bool:
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO interview_summaries
                    (conversation_id, user_id, strengths, weaknesses, updated_at)
                SELECT c.id, c.user_id, CAST(:strengths AS jsonb),
                       CAST(:weaknesses AS jsonb), now()
                FROM conversations c
                WHERE c.id = CAST(:conversation_id AS uuid)
                  AND c.user_id = :user_id
                ON CONFLICT (conversation_id) DO NOTHING
                RETURNING conversation_id
                """
            ),
            {
                "conversation_id": conversation_id,
                "user_id": user_id,
                "strengths": json.dumps(strengths),
                "weaknesses": json.dumps(weaknesses),
            },
        ).one_or_none()
    return row is not None