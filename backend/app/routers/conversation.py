from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_auth
from app.schemas.analysis import ResumeAnalysis
from app.schemas.evaluation import AnswerEvaluation
from app.schemas.interviewConfig import InterviewConfig
from app.schemas.questions import InterviewQuestion
from app.schemas.resume import ResumeSchema
from app.services.conversation_repository import (
    ConversationError,
    get_conversation_for_answer,
    insert_conversation,
    list_conversations,
    load_conversation,
    load_resume_for_conversation,
    save_answer,
    save_summary,
)
from app.services.evaluation_service import answer_evaluation
from app.services.question_service import generate_questions
from app.services.summary_service import summarise_interview


router = APIRouter(prefix="/conversations", tags=["conversations"])


class CreateConversationRequest(BaseModel):
    resume_id: UUID
    skills: list[str]
    question_count: int = Field(ge=1, le=20)


class CreateConversationResponse(BaseModel):
    id: UUID
    questions: list[dict]


class ConversationSummary(BaseModel):
    id: UUID
    skills: list[str]
    question_count: int
    filename: str
    created_at: datetime
    has_summary: bool


class SummaryOut(BaseModel):
    strengths: list[str]
    weaknesses: list[str]
    updated_at: datetime


class ConversationDetail(BaseModel):
    id: UUID
    skills: list[str]
    question_count: int
    filename: str
    created_at: datetime
    questions: list[dict]
    summary: SummaryOut | None


class AnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=5000)


@router.get("", response_model=list[ConversationSummary])
def list_conversations_endpoint(auth_state=Depends(require_auth)):
    user_id = auth_state.payload["sub"]
    return list_conversations(user_id=user_id)


@router.get("/{conversation_id}", response_model=ConversationDetail)
def load_conversation_endpoint(
    conversation_id: UUID,
    auth_state=Depends(require_auth),
):
    user_id = auth_state.payload["sub"]

    row = load_conversation(user_id=user_id, conversation_id=str(conversation_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    summary = None
    if row["has_summary"]:
        summary = {
            "strengths": row["strengths"],
            "weaknesses": row["weaknesses"],
            "updated_at": row["updated_at"],
        }

    return ConversationDetail(
        id=row["id"],
        skills=row["skills"],
        question_count=row["question_count"],
        filename=row["filename"],
        created_at=row["created_at"],
        questions=row["questions"],
        summary=summary,
    )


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


@router.post(
    "/{conversation_id}/questions/{index}/answer",
    response_model=AnswerEvaluation,
)
def answer_question_endpoint(
    conversation_id: UUID,
    index: int,
    request: AnswerRequest,
    auth_state=Depends(require_auth),
):
    user_id = auth_state.payload["sub"]
    answer = request.answer.strip()
    if not answer:
        raise HTTPException(status_code=400, detail="Answer cannot be empty.")

    # 1. Read the conversation and check the question (no model call yet).
    row = get_conversation_for_answer(
        user_id=user_id,
        conversation_id=str(conversation_id),
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if row["has_summary"]:
        raise HTTPException(
            status_code=409,
            detail="This interview has already been finished.",
        )

    questions = row["questions"]
    if index < 0 or index >= len(questions):
        raise HTTPException(status_code=404, detail="Question not found.")
    if questions[index]["answer"] is not None:
        raise HTTPException(
            status_code=409,
            detail="This question has already been answered.",
        )

    # 2. Evaluate the answer. No transaction is open during this slow call.
    evaluation = answer_evaluation(
        resume=ResumeSchema.model_validate(row["parsed"]),
        question=InterviewQuestion.model_validate(questions[index]),
        answer=answer,
    )

    # 3. Save it. The save only succeeds if the question is still unanswered and the interview has not been finished.
    saved = save_answer(
        user_id=user_id,
        conversation_id=str(conversation_id),
        index=index,
        answer=answer,
        evaluation=evaluation.model_dump(),
    )
    if not saved:
        raise HTTPException(
            status_code=409,
            detail="This question has already been answered or the interview is finished.",
        )

    return evaluation


@router.post("/{conversation_id}/end", response_model=SummaryOut)
def end_interview_endpoint(
    conversation_id: UUID,
    auth_state=Depends(require_auth),
):
    user_id = auth_state.payload["sub"]
    cid = str(conversation_id)

    row = load_conversation(user_id=user_id, conversation_id=cid)
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    # Finishing again returns the saved summary. No second row is written.
    if not row["has_summary"]:
        answered = [
            {
                "question": q["question"],
                "answer": q["answer"],
                "evaluation": q["evaluation"],
            }
            for q in row["questions"]
            if q["answer"] is not None
        ]
        if not answered:
            raise HTTPException(
                status_code=400,
                detail="Answer at least one question before finishing.",
            )

        # 1. Model call. No transaction is open during this slow call.
        result = summarise_interview(answered)

        # 2. Save. If a concurrent request saved first, nothing is written,
        #    and the reload below returns the summary that was saved.
        save_summary(
            user_id=user_id,
            conversation_id=cid,
            strengths=result.strengths,
            weaknesses=result.weaknesses,
        )
        row = load_conversation(user_id=user_id, conversation_id=cid)

    return SummaryOut(
        strengths=row["strengths"],
        weaknesses=row["weaknesses"],
        updated_at=row["updated_at"],
    )