"""The licence slot: what edition this server runs, and what it's allowed.

Keevah has no licence today: every server is Self-hosted, with no limits. This is the place a future cloud or edge
(multi-tenant) edition plugs in. A licence would be a file in the identity folder (`identity/licence`), bound to
this server's id; backups leave that folder out by design, so a licence never travels to another machine with a
backup. Issuing and checking licences isn't built yet.
"""
from dataclasses import dataclass, field
from typing import Literal, Protocol

from backend.services import identity

Edition = Literal["self-hosted"]
EDITION_LABELS = {"self-hosted": "Self-hosted"}


class Licence(Protocol):
    edition: str
    status: Literal["active", "not_activated", "expired"]
    limits: dict  # e.g. {"organisations": 25}; empty: no limits
    bound_to: str  # the server id it was issued for


@dataclass(frozen=True)
class SelfHosted:
    """Today's only edition: always valid, no limits."""
    bound_to: str
    edition: str = "self-hosted"
    status: Literal["active", "not_activated", "expired"] = "active"
    limits: dict = field(default_factory=dict)


def current() -> Licence:
    return SelfHosted(bound_to=identity.server_id())


def label(edition: str) -> str:
    return EDITION_LABELS.get(edition, edition)
