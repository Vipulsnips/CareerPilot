from fastapi import UploadFile

from app.services.pdf_service import extract_text
from app.services.llm_service import parse_resume_with_llm
from app.services.analysis_service import analyse_resume
from app.services.resume_repository import delete_resume, insert_resume
from app.logging_config import logger
from app.services.rag.ingestion_service import index_resume


async def process_resume(
    file: UploadFile,
    user_id: str,
):
    logger.info(
        "Resume processing started",
        extra={"event": "resume_processing_started"},
    )

    text = await extract_text(file)
    resume = parse_resume_with_llm(text)
    analysis = analyse_resume(resume)

    resume_id = insert_resume(
        user_id=user_id,
        filename=file.filename or "resume.pdf",
        parsed=resume.model_dump(),
        analysis=analysis.model_dump(),
    )

    try:
        index_resume(
            resume=resume,
            user_id=user_id,
            resume_id=resume_id,
        )
    except Exception:
        delete_resume(resume_id)
        logger.exception(
            "Resume indexing failed",
            extra={"event": "resume_indexing_failed"},
        )
        raise

    logger.info(
        "Resume processing completed",
        extra={"event": "resume_processing_completed"},
    )

    return {
        "resume_id": resume_id,
        "resume": resume,
        "analysis": analysis,
    }