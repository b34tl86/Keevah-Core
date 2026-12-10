"""About Keevah (#62): the manuals' sections for the reading view, and Ask for help.

Both need an organisation's permission (guide.view, guide.ask; every built-in role holds both) and are open to super
admins, who hold every permission. Asking is limited to ASK_LIMIT per person, on top of guide_ask's limit on
questions with Gemini at once. Nothing about a question is audited or kept.
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.permissions import Cap
from backend.routers.auth import reported_caps
from backend.schemas.guide import AskAnswer, AskGuide, SectionOut, SectionPage
from backend.services import guide_ask, guide_blocks, guide_corpus
from backend.services.scope import OrgScope

router = APIRouter(prefix="/api/guide", tags=["guide"])

VIEW = org_scope(Cap.GUIDE_VIEW, allow_platform=True)
ASK = org_scope(Cap.GUIDE_ASK, allow_platform=True)
ASK_LIMIT = "20/hour"  # each question can cost a Gemini call on the platform's key
# main.py refuses a bigger body unread (413). A question of 500 characters and 6 turns of 4,000 fit in Latin letters;
# other scripts take 2 or 3 bytes a character, so the dashboard sends each turn's first 1,500 (all the model reads).
MAX_BODY = 40_960
TOO_BIG = "That's too long to send. Start a new conversation and ask again."
NOT_FOUND = "There's no such section in the guide."
UNAVAILABLE = "Help isn't available right now. Try again in a moment."
ERRORS: dict[type[guide_ask.AskError], tuple[int, dict]] = {
    guide_ask.NoKey: (status.HTTP_409_CONFLICT, {
        "code": "no_key",
        "message": "AI help isn't set up. Ask your administrator to add a Gemini key in Settings → AI models."}),
    guide_ask.Busy: (status.HTTP_429_TOO_MANY_REQUESTS, {
        "code": "busy", "message": "Lots of people are asking right now. Try again in a moment."}),
    guide_ask.AiTimeout: (status.HTTP_504_GATEWAY_TIMEOUT, {"code": "timeout", "message": UNAVAILABLE}),
    guide_ask.AiUnavailable: (status.HTTP_502_BAD_GATEWAY, {"code": "ai_unavailable", "message": UNAVAILABLE}),
}


def _per_person(request: Request) -> str:
    return f"user:{getattr(request.state, 'user_id', 'anonymous')}"


@router.get("/sections", response_model=list[SectionOut])
def list_sections(_scope: OrgScope = Depends(VIEW)):
    return guide_corpus.index()


@router.get("/sections/{anchor}", response_model=SectionPage, response_model_exclude_none=True)
def get_section(anchor: str, _scope: OrgScope = Depends(VIEW)):
    section = guide_corpus.get(anchor)
    if section is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return {"anchor": section.anchor, "title": section.title, "manual": section.manual, "path": list(section.path),
            "blocks": guide_blocks.parse(section.text)}


@router.post("/ask", response_model=AskAnswer)
@limiter.limit(ASK_LIMIT, key_func=_per_person)
async def ask(request: Request, body: AskGuide, db: Session = Depends(get_db), scope: OrgScope = Depends(ASK)):
    # The links follow what the dashboard shows the person: no Appointments while the organisation has it off.
    try:
        return await guide_ask.answer(db, reported_caps(scope), body.question, body.history)
    except guide_ask.AskError as exc:
        code, detail = ERRORS.get(type(exc), ERRORS[guide_ask.AiUnavailable])
        busy = code == status.HTTP_429_TOO_MANY_REQUESTS
        raise HTTPException(code, detail, headers={"Retry-After": "5"} if busy else None) from None
