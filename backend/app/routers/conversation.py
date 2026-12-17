from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_auth
from app.schemas.analysis import ResumeAnalysis
from app.schemas.interviewConfig import InterviewConfig
from app.schemas.resume import ResumeSchema
from app.services.conversation_repository import (
    ConversationError,
    insert_conversation,
    load_resume_for_conversation,
)
from app.services.question_service import generate_questions


router = APIRouter(prefix="/conversations", tags=["conversations"])


class CreateConversationRequest(BaseModel):
    resume_id: UUID
    skills: list[str]
    question_count: int = Field(ge=1, le=20)


class CreateConversationResponse(BaseModel):
    id: UUID
    questions: list[dict]


@router.post("", response_model=CreateConversationResponse)
def create_conversation_endpoint(
    request: CreateConversationRequest,
    auth_state=Depends(require_auth),
):
    user_id = auth_state.payload["sub"]
    resume_id = str(request.resume_id)

    # 1. Read and check the resume (short database read, no model call yet).
    try:
        parsed, analysis = load_resume_for_conversation(
            user_id=user_id,
            resume_id=resume_id,
            skills=request.skills,
        )
    except ConversationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # 2. Generate the questions. No transaction is open during this slow call.
    generated = generate_questions(
        resume=ResumeSchema.model_validate(parsed),
        analysis=ResumeAnalysis.model_validate(analysis),
        config=InterviewConfig(
            skills=request.skills,
            question_count=request.question_count,
        ),
    )
    if not generated.questions:
        raise HTTPException(
            status_code=502,
            detail="Could not generate questions. Please try again.",
        )
    questions = [
        {
            "question": q.question,
            "category": q.category,
            "difficulty": q.difficulty,
            "answer": None,
            "evaluation": None,
        }
        for q in generated.questions
    ]

    # 3. Save the conversation and its questions in one insert.
    conversation_id = insert_conversation(
        user_id=user_id,
        resume_id=resume_id,
        skills=request.skills,
        question_count=request.question_count,
        questions=questions,
    )

    return CreateConversationResponse(id=UUID(conversation_id), questions=questions)