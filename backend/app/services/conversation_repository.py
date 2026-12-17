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