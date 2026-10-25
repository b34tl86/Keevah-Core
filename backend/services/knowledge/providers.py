"""The outside services the knowledge base uses. Tests replace these three functions with fakes."""
from backend.config import settings
from backend.services.knowledge import ask, crawl, index


def embedder() -> index.Embedder:
    return index.gemini_embedder(settings.gemini_api_key, settings.gemini_embedding_model)


def answerer(model: str) -> ask.Answerer:
    return ask.gemini_answerer(settings.gemini_api_key, model)


def fetcher() -> crawl.Fetcher:
    return crawl.httpx_fetcher()
