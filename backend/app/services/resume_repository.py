import json

from sqlalchemy import text

from app.core.database import engine


def insert_resume(
    user_id: str,
    filename: str,
    parsed: dict,
    analysis: dict,
) -> str:
    with engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO resumes (user_id, filename, parsed, analysis)
                VALUES (
                    :user_id,
                    :filename,
                    CAST(:parsed AS jsonb),
                    CAST(:analysis AS jsonb)
                )
                RETURNING id
                """
            ),
            {
                "user_id": user_id,
                "filename": filename,
                "parsed": json.dumps(parsed),
                "analysis": json.dumps(analysis),
            },
        ).one()
    return str(row.id)


def delete_resume(resume_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM resumes WHERE id = CAST(:id AS uuid)"),
            {"id": resume_id},
        )