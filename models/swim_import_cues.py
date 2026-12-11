"""Preserve literal trainer cues with a defensible link in the initial Coach draft."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
import re

from pydantic import TypeAdapter, ValidationError

from models.swim_program import Instructions
from models.swim_program_v2 import (
    AttemptsQuantity, SwimGroupV2, SwimNodeV2, SwimProgramDocumentV2, SwimStepV2, UnresolvedStep,
)


_CLAUSE_BREAK = re.compile(r"[;\r\n]+|(?<=[.!?])(?=\s)|\+(?=\s*\d+\s*(?:м|m)\b)|\Z", re.IGNORECASE)
_PACE_RATE = re.compile(r"\b\d{1,2}[:.]\d{2}\s*(?:/|на)\s*\d+\s*(?:м|m)\b", re.IGNORECASE)
_PACE_WORD = re.compile(r"\b(?:темп(?:а|у|е|ом)?|pace)\b", re.IGNORECASE)
_PACE_PRESCRIPTION = re.compile(
    r"\b\d{1,2}[:.]\d{2}\b|\b(?:темп|pace)\s*[:=—]|"
    r"\b(?:километров\w*|соревновательн\w*|ровн\w*|заданн\w*|"
    r"держ\w*|сбав\w*|сохраня\w*|поддерж\w*)\b",
    re.IGNORECASE,
)
_EFFORT_PRESCRIPTION = re.compile(
    r"\b(?:усили[ея]\s*(?=[:=—]|\d)|effort\s*(?=[:=—]|\d)|"
    r"ускор(?:ься|яй(?:ся|те)?|яйтесь)\b|"
    r"(?:плыви(?:те)?|работай(?:те)?)\b[^;.!?]{0,40}\b(?:сильнее|мощнее|быстрее|легче)\b)",
    re.IGNORECASE,
)
_REPEAT_SCOPE = re.compile(
    r"\b(?:кажд[а-яё]*\b[^;.!?]{0,40}\b(?:повтор[а-яё]*|круг[а-яё]*)|"
    r"от повтора к повтору|every\b[^;.!?]{0,40}\b(?:rep(?:eat)?|round)s?)\b",
    re.IGNORECASE,
)
_DOSE_BEFORE_PACE = re.compile(r"^\d+\s*(?:м|m)\s+(?=(?:темп|pace)\b)", re.IGNORECASE)
_OUTER_CLOSERS = {")": "(", "]": "["}
_RELATIVE_EFFORT = re.compile(r"\b(?:сильнее|мощнее|быстрее|легче|усилить|harder|faster|easier)\b", re.IGNORECASE)
_INSTRUCTIONS = TypeAdapter(Instructions)


class CueScopeUnclear(ValueError):
    """The source cue needs a narrower source link or an explicit clarification."""


@dataclass(frozen=True)
class Clause:
    start: int
    end: int
    text: str


def _clauses(source: str) -> Iterator[Clause]:
    start = 0
    for separator in _CLAUSE_BREAK.finditer(source):
        raw = source[start:separator.start()]
        text = raw.strip()
        core = text.rstrip(".!?").rstrip()
        # A leg span may end before the enclosing series' closing parenthesis.
        end = len(core)
        if core and core[-1] in _OUTER_CLOSERS:
            counts = Counter(core)
            while end and (opening := _OUTER_CLOSERS.get(core[end - 1])):
                closing = core[end - 1]
                if counts[closing] <= counts[opening]:
                    break
                counts[closing] -= 1
                end -= 1
                while end and core[end - 1].isspace():
                    end -= 1
        bound = core[:end]
        if bound:
            first = start + len(raw) - len(raw.lstrip())
            yield Clause(first, first + len(bound), text if bound == core else bound)
        start = separator.end()


def _is_prescription(clause: Clause) -> bool:
    text = clause.text
    return bool(
        _EFFORT_PRESCRIPTION.search(text)
        or _PACE_RATE.search(text)
        or (_PACE_WORD.search(text) and _PACE_PRESCRIPTION.search(text))
        or (_REPEAT_SCOPE.search(text) and _RELATIVE_EFFORT.search(text))
    )


def _nodes(
    steps: list[SwimNodeV2], ancestors: tuple[str, ...] = (),
) -> Iterator[tuple[SwimNodeV2, tuple[str, ...]]]:
    for node in steps:
        yield node, ancestors
        if isinstance(node, SwimGroupV2):
            yield from _nodes(node.steps, (*ancestors, node.id))


def _normalized(text: str) -> str:
    words = " ".join(text.casefold().split()).rstrip(".!?")
    return _DOSE_BEFORE_PACE.sub("", words)


def _covering_width(node: SwimNodeV2, cue: Clause) -> int | None:
    return min(
        (span.end - span.start for span in node.source_spans
         if span.start <= cue.start and cue.end <= span.end),
        default=None,
    )


def preserve_trainer_cues(document: SwimProgramDocumentV2) -> None:
    """Copy recognized clauses verbatim, without interpreting pace or effort values."""
    cues = [clause for clause in _clauses(document.source_text) if _is_prescription(clause)]
    if not cues:
        return
    linked_nodes = [entry for workout in document.workouts for entry in _nodes(workout.steps)]
    nodes = [node for node, _ in linked_nodes]
    # Match the author's words, not paraphrases or other nodes citing the same range.
    written = {
        node.id: {_normalized(clause.text) for clause in _clauses(node.instructions)}
        for node in nodes
    }
    occurrences = Counter(_normalized(cue.text) for cue in cues)
    for cue in cues:
        text = _normalized(cue.text)
        if any(isinstance(node, UnresolvedStep) and _covering_width(node, cue) is not None
               and text in written[node.id] for node in nodes):
            continue
        repeated = _REPEAT_SCOPE.search(cue.text) is not None
        candidates = [
            (width, node, ancestors)
            for node, ancestors in linked_nodes
            if (
                isinstance(node, SwimGroupV2)
                or isinstance(node, SwimStepV2) and (not repeated or isinstance(node.quantity, AttemptsQuantity))
            ) and (width := _covering_width(node, cue)) is not None
        ]
        if not candidates:
            raise CueScopeUnclear
        width, target, ancestors = min(candidates, key=lambda match: match[0])
        # A narrower child can refine its own enclosing series. Competing branches
        # and identical parent/child links cannot establish who owns a cue.
        if any(node.id != target.id and (other_width == width or node.id not in ancestors)
               for other_width, node, _ in candidates):
            raise CueScopeUnclear
        if any(
            node.id != target.id and text in written[node.id]
            and (occurrences[text] == 1 or _covering_width(node, cue) is not None)
            for node in nodes
        ):
            raise CueScopeUnclear
        if text not in written[target.id]:
            combined = "\n".join(filter(None, [target.instructions, cue.text]))
            try:
                target.instructions = _INSTRUCTIONS.validate_python(combined)
            except ValidationError:
                raise CueScopeUnclear from None
            written[target.id].add(text)
