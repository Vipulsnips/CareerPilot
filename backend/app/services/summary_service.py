import json

from app.prompts.summary_prompt import SYSTEM_PROMPT, USER_PROMPT_TEMPLATE
from app.schemas.summary import SummaryResult
from app.services.gemini_service import generate_structured_response


def summarise_interview(exchanges: list[dict]) -> SummaryResult:
    user_prompt = USER_PROMPT_TEMPLATE.format(
        exchanges=json.dumps(exchanges, indent=2),
    )
    return generate_structured_response(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=SummaryResult,
    )