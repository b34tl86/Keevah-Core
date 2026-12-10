"""Ask for help and the manual's reading view (#62)."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from backend.schemas.common import STRICT_INPUT

MAX_QUESTION = 500
MAX_TURNS = 6
MAX_TURN_TEXT = 4000  # an answer sent back as it came (800 tokens); the model is given each turn's first 1,500


class Turn(BaseModel):
    """One turn of the conversation so far, as the dashboard holds it: the model reads it as text, never as orders."""

    model_config = STRICT_INPUT

    role: Literal["user", "assistant"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TURN_TEXT)]


class AskGuide(BaseModel):
    model_config = STRICT_INPUT

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION)]
    history: list[Turn] = Field(default_factory=list, max_length=MAX_TURNS)


class Source(BaseModel):
    """A manual section the answer was given from: its title, and its anchor for /about/guide/<anchor>."""

    title: str
    anchor: str


class Link(BaseModel):
    """A page of the dashboard the answer points to, which the person can open."""

    label: str  # "Open Staff directory"
    to: str  # "/settings/staff"


class AskAnswer(BaseModel):
    answer: str  # plain text: paragraphs and numbered lines, no Markdown or HTML
    sources: list[Source]  # the sections whose text the answer came from, best first; none when not grounded
    links: list[Link]
    # True: answered from the manual's sections (the sources). False: the guide doesn't cover the question (the fixed
    # message, or the model said so), and there are no sources to show.
    grounded: bool
    truncated: bool = False  # the model ran out of room: the answer stops short, and the dashboard says so


class SectionOut(BaseModel):
    anchor: str
    title: str
    manual: Literal["admin", "using"]
    path: list[str]


class Inline(BaseModel):
    """A run of text; the marks are present only when they apply (the route leaves out the ones that are null)."""

    text: str
    bold: bool | None = None
    code: bool | None = None
    href: str | None = None  # "/..." in the dashboard, or "https://..."


Inlines = list[Inline]


class HeadingBlock(BaseModel):
    type: Literal["heading"]
    level: int
    text: str


class ParagraphBlock(BaseModel):
    type: Literal["paragraph"]
    inlines: Inlines


class ListBlock(BaseModel):
    type: Literal["list"]
    ordered: bool
    depth: int  # 0 for a list, 1 for one under an item of the list before it, and so on
    start: int | None = None  # an ordered list's first number, as the manual writes it
    items: list[Inlines]


class TableBlock(BaseModel):
    type: Literal["table"]
    header: list[Inlines]
    rows: list[list[Inlines]]


class CodeBlock(BaseModel):
    type: Literal["code"]
    text: str


Block = Annotated[HeadingBlock | ParagraphBlock | ListBlock | TableBlock | CodeBlock, Field(discriminator="type")]


class SectionPage(SectionOut):
    blocks: list[Block]
