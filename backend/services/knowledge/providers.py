"""The outside services the knowledge base uses. Tests replace these functions with fakes."""
from backend.config import settings
from backend.services.knowledge import ask, crawl, index

_embedders: dict[tuple[str, str, str], index.Embedder] = {}


def _embedder(task_type: str) -> index.Embedder:
    """One client per (key, model, task type), reused: a live call must not pay to build one for every lookup."""
    key = (settings.gemini_api_key, settings.gemini_embedding_model, task_type)
    if key not in _embedders:
        _embedders[key] = index.gemini_embedder(*key)
    return _embedders[key]


def document_embedder() -> index.Embedder:
    """For what is searched: chunks of documents and pages, and notes."""
    return _embedder(index.DOCUMENT_TASK)


def question_embedder() -> index.Embedder:
    """For what is asked: a caller's question on a live call, or an admin's in Ask Keevah."""
    return _embedder(index.QUESTION_TASK)


def answerer(model: str) -> ask.Answerer:
    return ask.gemini_answerer(settings.gemini_api_key, model)


def fetcher() -> crawl.Fetcher:
    return crawl.httpx_fetcher()
