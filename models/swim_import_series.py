"""Verify the bounded Markdown week format before accepting an initial Coach parse."""

from __future__ import annotations

from dataclasses import dataclass
import re

from models.swim_import import InitialContent
from models.swim_program_v2 import (
    CountRepeat, DistanceQuantity, IntegerRange, RestStepV2, SourceSpan, SwimGroupV2,
    SwimNodeV2, SwimStepV2, SwimWorkoutV2,
)

_WEEK = re.compile(r"##\s*Неделя\s*№?\s*\d+\s*:?", re.I)
_WORKOUT = re.compile(r"###\s*ДЗ\s*№?\s*(\d+)\s*:?", re.I)
_ROUNDS = re.compile(r"(\d{1,3})\s+круг(?:а|ов)?\s*:", re.I)
_DOSE = re.compile(r"(?:(\d{1,3})\s*[xх×]\s*)?(\d{1,6})\s*[мm]\b", re.I)
_REST = re.compile(
    r"\bотдых\s*[:—-]?\s*(?P<approx>\\?~|≈|около\s+)?\s*"
    r"(?P<amount>\d{1,5})\s*(?P<unit>выдох(?:а|ов)?|секунд(?:а|ы|у)?|сек|с)\b", re.I,
)
_BREATH_NOTE = re.compile(r"(?:(?:не)?ч[её]тн(?:ые|ых)|дыхани[ея]|чередовать дыхание)\b", re.I)
_NUMBER_WORDS = ("одного", "двух", "трех", "четырех", "пяти", "шести", "семи", "восьми", "девяти", "десяти")
_MARKER = re.compile(r"^(?:[-*•–—]|▪️?)\s*")


class SeriesMismatch(ValueError):
    """A dose, a rest or a whole source line cannot be accounted for."""


class RoundScopeUnclear(ValueError):
    def __init__(self, meters: int):
        self.meters = meters
        super().__init__("round scope unclear")


@dataclass(frozen=True)
class _Line:
    raw: str
    span: SourceSpan

    @property
    def text(self) -> str:
        return _MARKER.sub("", self.raw)


def _lines(source: str) -> list[_Line]:
    rows = []
    for match in re.finditer(r"[^\r\n]+", source):
        raw = match.group()
        if raw.strip():
            start = match.start() + len(raw) - len(raw.lstrip())
            text = raw.strip()
            rows.append(_Line(text, SourceSpan(start=start, end=start + len(text))))
    return rows


def _count(n: int) -> IntegerRange:
    return IntegerRange(minimum=n, maximum=n)


def _group(node: SwimNodeV2 | None, line: _Line, count: int, steps: list[SwimNodeV2]) -> SwimGroupV2:
    repeat = CountRepeat(kind="count", count=_count(count))
    if isinstance(node, SwimGroupV2):
        if node.repeat != repeat:
            raise SeriesMismatch
        node.source_spans = [line.span]
        return node
    return SwimGroupV2(
        kind="group", id=f"series.{line.span.start}", name=f"{count} повторов",
        repeat=repeat, steps=steps, source_spans=[line.span],
    )


def _preserve(node: SwimStepV2 | SwimGroupV2, text: str) -> None:
    if text and text not in node.instructions:
        node.instructions = "\n".join(filter(None, (node.instructions, text)))


def _series(line: _Line, match: re.Match[str], node: SwimNodeV2) -> SwimGroupV2 | SwimStepV2:
    repeats, meters = match.groups()
    # Ignore a parenthesized breakdown within the declared metres, never
    # consume a second prescription by covering the whole source line.
    suffix = line.text[match.end():]
    outside = re.sub(r"\([^()]*\)", "", suffix)
    if _DOSE.search(outside) or re.search(r"\d\s*[xх×]\s*\d", suffix, re.I):
        raise SeriesMismatch
    if isinstance(node, SwimGroupV2):
        if not repeats or len(node.steps) > 2:
            raise SeriesMismatch
        swim = node.steps[0]
    else:
        swim = node
    if not (
        isinstance(swim, SwimStepV2) and isinstance(swim.quantity, DistanceQuantity)
        and swim.quantity.meters == int(meters)
    ):
        raise SeriesMismatch
    if not repeats:
        swim.source_spans = [line.span]
        _preserve(swim, line.text[match.end():].strip(" ,—-"))
        return swim

    group = _group(node, line, int(repeats), [swim])
    # The enclosing group owns the prescription. A narrower child link
    # keeps series-wide pace/effort cues from acquiring two equal targets.
    offset = line.span.end - len(line.text)
    swim.source_spans = [SourceSpan(start=offset + match.start(2), end=offset + match.end())]
    rest = _REST.search(line.text, match.end())
    if not rest:
        if len(group.steps) != 1 or re.search(r"\bотдых\b", line.text, re.I):
            raise SeriesMismatch
    else:
        if (
            len(re.findall(r"\bотдых\b", line.text, re.I)) != 1
            or re.search(r"\bили\b|\d+\s*(?:сек\w*|с|выдох\w*)\b", line.text[rest.end():], re.I)
        ):
            raise SeriesMismatch
        span = SourceSpan(start=offset + rest.start(), end=offset + rest.end())
        amount = _count(int(rest["amount"]))
        breaths = rest["unit"].lower().startswith("выдох")
        mode = "open" if breaths else "approximate" if rest["approx"] else "fixed"
        if len(group.steps) == 2:
            pause = group.steps[1]
            if not isinstance(pause, RestStepV2) or pause.mode != mode or (
                pause.breaths if breaths else pause.seconds
            ) != amount:
                raise SeriesMismatch
            pause.source_spans = [span]
        else:
            group.steps.append(RestStepV2(
                id=f"rest.{span.start}", kind="rest", mode=mode, source_spans=[span],
                breaths=amount if breaths else None, seconds=None if breaths else amount,
            ))
    # Move verbatim copies of the series text to its owner before the
    # general pace/effort check. Keep any unrelated child instructions.
    for sentence in re.split(r"(?<=[.!?])\s+|\n", line.raw):
        for copy in (sentence, _MARKER.sub("", sentence)):
            swim.instructions = swim.instructions.replace(copy, "").strip()
    _preserve(group, line.raw)
    return group


def _scope(text: str, rounds: int, meters: int) -> str | None:
    """Only explicit declarations about the tail count as evidence."""
    text = " ".join(text.lower().replace("ё", "е").split()).strip(" .!")
    text = re.sub(r"\s*[,—–:-]\s*", " ", text)
    for n, word in enumerate(_NUMBER_WORDS, 1):
        text = re.sub(rf"\b{word}\b", str(n), text)
    prefix = (
        rf"(?:(?:последние |завершающее )?(?:купание )?"
        rf"{meters}\s*(?:м(?:етров)?|m) (?:купание |купания |заминка )?|купание )?"
        r"(?:плыть |плывем |делать )?"
    )
    if re.fullmatch(prefix + r"(?:в каждом круге|в каждом кругу|после каждого круга|каждый круг)", text):
        return "each"
    if re.fullmatch(
        prefix + rf"(?:только )?(?:один раз )?после (?:последнего круга|(?:всех )?(?:{rounds} )?кругов)(?: один раз)?",
        text,
    ):
        return "after"
    return None


def _align_workout(workout: SwimWorkoutV2, rows: list[_Line], answer: str) -> None:
    workout.source_spans = [rows[0].span]
    doses = []
    header = None
    for line in rows[1:]:
        if count := _ROUNDS.fullmatch(line.text):
            if header:
                raise SeriesMismatch
            header = (len(doses), line, int(count[1]))
        elif dose := _DOSE.match(line.text):
            doses.append((line, dose, []))
        elif doses and doses[-1][1][1] and _BREATH_NOTE.match(line.text):
            doses[-1][2].append(line)
        else:
            raise SeriesMismatch

    nodes = list(workout.steps)
    outer = None
    if header:
        index, line, count = header
        if len(doses) - index < 2:
            raise SeriesMismatch
        if index < len(nodes) and isinstance(nodes[index], SwimGroupV2):
            outer = nodes[index]
            if len(outer.steps) < len(doses) - index - 1:
                raise SeriesMismatch
            nodes[index:index + 1] = outer.steps
    if len(nodes) != len(doses):
        raise SeriesMismatch

    aligned = []
    for node, (line, dose, notes) in zip(nodes, doses):
        step = _series(line, dose, node)
        for note in notes:
            _preserve(step, note.text)
            step.source_spans.append(note.span)
        aligned.append(step)

    if header:
        index, line, count = header
        tail, dose, _ = doses[-1]
        meters = int(dose[2])
        scope = _scope(tail.text, count, meters) or _scope(answer, count, meters)
        if not scope:
            raise RoundScopeUnclear(meters)
        end = len(aligned) - int(scope == "after")
        children = aligned[index:end]
        group = _group(outer, line, count, children)
        group.steps = children
        aligned[index:end] = [group]
    workout.steps = aligned


def reconcile_series(source: str, content: InitialContent, *, answer: str = "") -> InitialContent:
    """Match only numbered Markdown homework weeks. No source or model inputs are mutated."""
    rows = _lines(source)
    if not rows or not _WEEK.fullmatch(rows[0].text):
        return content
    starts = [i for i, row in enumerate(rows) if _WORKOUT.fullmatch(row.text)]
    if not starts or not any(
        _ROUNDS.fullmatch(row.text) or (match := _DOSE.match(row.text)) and match[1]
        for row in rows
    ):
        return content
    if starts[0] != 1 or len(starts) != len(content.workouts):
        raise SeriesMismatch
    result = content.model_copy(deep=True)
    result.source_spans = [rows[0].span]
    if sum(bool(_ROUNDS.fullmatch(row.text)) for row in rows) > 1:
        answer = ""  # One answer cannot resolve the boundaries of several blocks.
    for workout, start, end in zip(result.workouts, starts, [*starts[1:], len(rows)]):
        _align_workout(workout, rows[start:end], answer)
    return InitialContent.model_validate(result.model_dump(mode="json"))
