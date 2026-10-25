"""The outside services the knowledge base uses. Tests replace these three functions with fakes."""
from backend.config import settings
from backend.services.knowledge import ask, crawl, index

_embedders: dict[tuple[str, str], index.Embedder] = {}


def embedder() -> index.Embedder:
    """One client per (key, model), reused: a live call must not pay to build one for every lookup."""
    key = (settings.gemini_api_key, settings.gemini_embedding_model)
    if key not in _embedders:
        _embedders[key] = index.gemini_embedder(*key)
    return _embedders[key]


def answerer(model: str) -> ask.Answerer:
    return ask.gemini_answerer(settings.gemini_api_key, model)


def fetcher() -> crawl.Fetcher:
    return crawl.httpx_fetcher()
