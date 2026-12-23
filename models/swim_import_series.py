"""Verify the bounded Markdown week format before accepting an initial Coach parse."""

from __future__ import annotations

from dataclasses import dataclass
import re

from models.swim_import import InitialContent
from models.swim_import_cues import PACE_RATE
from models.swim_program_v2 import (
    CountRepeat, DistanceQuantity, IntegerRange, RestStepV2, SourceSpan, SwimGroupV2,
    SwimNodeV2, SwimStepV2, SwimWorkoutV2, UnresolvedStep,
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
    def __init__(self, meters: int, *, workout: str, block: str, tail: str):
        self.meters = meters
        self.workout = workout
        self.block = block
        self.tail = tail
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


_ALTERNATIVE = re.compile(
    r"\b(?:или|либо|вместо|выбор\w*|желани\w*|примерно|около|до|от|кроме|затем|потом|часть|раз\w{0,1}|если|не)\b", re.I
)


def _alternation(text: str) -> str | None:
    """One exact distance with a flat parenthesized breakdown, never a series."""
    dose = _DOSE.match(text)
    if not dose or dose[1] or _ALTERNATIVE.search(text):
        return None
    description, _, body = text[dose.end():].partition("(")
    if not re.fullmatch(r"[a-zа-яё\s,]*", description, re.I) or not body.endswith(")"):
        return None
    # A plus inside the name of the drill 2+1 is not an extra distance.
    legs = re.split(r"\+(?=\s*[0-9]{1,6}\s*[мm]\b)", body[:-1], flags=re.I)
    if len(legs) not in (2, 3):
        return None
    meters = []
    for leg in legs:
        leg = leg.strip()
        match = _DOSE.match(leg)
        if not match or match[1] or not int(match[2]):
            return None
        name = re.sub(r"\b2\+1\b", " ", leg[match.end():])
        if not re.fullmatch(r"[a-zа-яё\s]*", name, re.I):
            return None
        meters.append(int(match[2]))
    total = int(dose[2])
    count, remainder = divmod(total, sum(meters))
    if not count or remainder:
        return None
    parts = " + ".join(f"{n} м" for n in meters)
    return f"{total} м = {count} × ({parts})"


def alternation_hints(source: str) -> str:
    """Send only verified numbers to the system prompt, never source text."""
    hints = []
    prefix = ""
    for line in _lines(source):
        if header := _WORKOUT.fullmatch(line.text):
            prefix = f"ДЗ {header[1]}, "
        elif fact := _alternation(line.text):
            hints.append(prefix + fact)
            if len(hints) >= 30:
                break
    if not hints:
        return ""
    return (
        "Не переспрашивай арифметику этих чередований. Для каждой строки сохрани один шаг "
        "с общей дистанцией и исходным чередованием в instructions:\n"
        + "\n".join(hints) + "\n"
    )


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


def _with_rests(nodes: list[SwimNodeV2]) -> list[tuple[SwimNodeV2, RestStepV2 | None]]:
    """Pair a standalone rest only with the immediately preceding swim."""
    pairs: list[tuple[SwimNodeV2, RestStepV2 | None]] = []
    for node in nodes:
        if isinstance(node, RestStepV2):
            if not pairs or pairs[-1][1] is not None or not isinstance(pairs[-1][0], SwimStepV2):
                raise SeriesMismatch
            pairs[-1] = (pairs[-1][0], node)
        else:
            pairs.append((node, None))
    return pairs


def _drop_note_unresolved(steps: list[SwimNodeV2], notes: list[_Line]) -> list[SwimNodeV2]:
    """A note copied into unresolved must not break the series alignment.

    The source note is appended to its repeated series below. The model sometimes
    also wraps the same note in an unresolved node; that duplicate instruction
    would otherwise make the node count disagree with the source doses.
    """
    if not notes:
        return steps

    def compact(value: str) -> str:
        return " ".join(value.casefold().replace("ё", "е").split())

    note_texts = [compact(note.text) for note in notes]

    def duplicates_notes(step: SwimNodeV2) -> bool:
        if not isinstance(step, UnresolvedStep):
            return False
        text = compact(step.instructions)
        if not all(note in text for note in note_texts):
            return False
        for note in sorted(note_texts, key=len, reverse=True):
            text = text.replace(note, "")
        return not re.search(r"\w", text)

    return [step for step in steps if not duplicates_notes(step)]


def _rest(line: _Line, start: int, pause: RestStepV2 | None) -> RestStepV2 | None:
    text = line.text
    rest = _REST.search(text, start)
    if not rest:
        if pause is not None or re.search(r"\bотдых\b", text, re.I):
            raise SeriesMismatch
        return None
    if (
        len(re.findall(r"\bотдых\b", text, re.I)) != 1
        or re.search(r"\bили\b|\d+\s*(?:сек\w*|с|выдох\w*)\b", text[rest.end():], re.I)
    ):
        raise SeriesMismatch
    offset = line.span.end - len(text)
    span = SourceSpan(start=offset + rest.start(), end=offset + rest.end())
    amount = _count(int(rest["amount"]))
    breaths = rest["unit"].lower().startswith("выдох")
    mode = "open" if breaths else "approximate" if rest["approx"] else "fixed"
    if pause is not None:
        if pause.mode != mode or (pause.breaths if breaths else pause.seconds) != amount:
            raise SeriesMismatch
        pause.source_spans = [span]
        return pause
    return RestStepV2(
        id=f"rest.{span.start}", kind="rest", mode=mode, source_spans=[span],
        breaths=amount if breaths else None, seconds=None if breaths else amount,
    )


def _check_single_dose(line: _Line, match: re.Match[str]) -> None:
    # Ignore a parenthesized breakdown within the declared metres, never
    # consume a second prescription by covering the whole source line.
    suffix = line.text[match.end():]
    outside = re.sub(r"\([^()]*\)", "", suffix)
    if _DOSE.search(PACE_RATE.sub("", outside)) or re.search(r"\d\s*[xх×]\s*\d", suffix, re.I):
        raise SeriesMismatch


def _series(
    line: _Line, match: re.Match[str], node: SwimNodeV2, pause: RestStepV2 | None,
) -> list[SwimNodeV2]:
    repeats, meters = match.groups()
    _check_single_dose(line, match)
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
        rest = _rest(line, match.end(), pause)
        return [swim, rest] if rest is not None else [swim]

    group = _group(node, line, int(repeats), [swim])
    # The enclosing group owns the prescription. A narrower child link
    # keeps series-wide pace/effort cues from acquiring two equal targets.
    offset = line.span.end - len(line.text)
    swim.source_spans = [SourceSpan(start=offset + match.start(2), end=offset + match.end())]
    if len(group.steps) == 2:
        if not isinstance(group.steps[1], RestStepV2):
            raise SeriesMismatch
        pause = group.steps[1]
    rest = _rest(line, match.end(), pause)
    group.steps = [swim, rest] if rest is not None else [swim]
    # Move verbatim copies of the series text to its owner before the
    # general pace/effort check. Keep any unrelated child instructions.
    for sentence in re.split(r"(?<=[.!?])\s+|\n", line.raw):
        for copy in (sentence, _MARKER.sub("", sentence)):
            swim.instructions = swim.instructions.replace(copy, "").strip()
    _preserve(group, line.raw)
    return [group]


def _scope(text: str, rounds: int, meters: int) -> str | None:
    """Only explicit declarations about the tail count as evidence."""
    text = " ".join(text.lower().replace("ё", "е").split()).strip(" .!")
    prefix = (
        rf"(?:(?:последние |завершающее )?(?:купание )?"
        rf"{meters}\s*(?:м(?:етров)?|m) (?:купание |купания |заминка )?|купание )?"
        r"(?:плыть |плывем |делать )?"
    )

    def match(candidate: str) -> str | None:
        candidate = re.sub(r"\s*[,—–:-]\s*", " ", candidate)
        for n, word in enumerate(_NUMBER_WORDS, 1):
            candidate = re.sub(rf"\b{word}\b", str(n), candidate)
        if re.fullmatch(prefix + r"(?:в каждом круге|в каждом кругу|после каждого круга|каждый круг)", candidate):
            return "each"
        if re.fullmatch(
            prefix + rf"(?:только )?(?:один раз )?после (?:последнего круга|(?:всех )?(?:{rounds} )?кругов)(?: один раз)?",
            candidate,
        ):
            return "after"
        return None

    direct = match(text)
    if direct:
        return direct
    choices = {
        choice
        for part in re.finditer(r"[^.!?;]+[.!?;]*", text)
        if "?" not in part.group(0)
        and (choice := match(part.group(0).strip(" .!"))) is not None
    }
    if len(choices) == 1:
        return choices.pop()
    return None


def rest_key(line: _Line) -> str:
    """Identify one repeated dose inside a specific immutable source."""
    return f"rest:{line.span.start}"


def boundary_key(workout: _Line, header: _Line, tail: _Line) -> str:
    """Offsets are meaningful only within one immutable source."""
    return f"{workout.span.start}:{header.span.start}:{tail.span.start}"


def _workout_layout(
    rows: list[_Line],
) -> tuple[list[tuple[_Line, re.Match[str], list[_Line]]], tuple[int, _Line, int] | None]:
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

    return doses, header


def _align_workout(workout: SwimWorkoutV2, rows: list[_Line], answer: str | dict[str, str]) -> bool:
    """Return whether this workout needed the user's answer to resolve a boundary."""
    workout.source_spans = [rows[0].span]
    doses, header = _workout_layout(rows)
    notes = [note for _, _, dose_notes in doses for note in dose_notes]
    workout.steps = _drop_note_unresolved(workout.steps, notes)
    nodes = _with_rests(workout.steps)
    outer = None
    if header:
        index, line, count = header
        if len(doses) - index < 2 or index >= len(nodes):
            raise SeriesMismatch
        candidate, _ = nodes[index]
        # With one node per dose the first group can already be the inner
        # series, even when its repeat count equals the number of rounds.
        inner_count = doses[index][1][1]
        if isinstance(candidate, SwimGroupV2) and (
            len(nodes) < len(doses) or not inner_count
            or candidate.repeat != CountRepeat(kind="count", count=_count(int(inner_count)))
            or isinstance(candidate.steps[0], SwimGroupV2)
        ):
            outer = candidate
            children = _with_rests(outer.steps)
            if len(children) < len(doses) - index - 1:
                raise SeriesMismatch
            nodes[index:index + 1] = children
    if len(nodes) != len(doses):
        raise SeriesMismatch

    aligned = []
    for (node, pause), (line, dose, notes) in zip(nodes, doses):
        steps = _series(line, dose, node, pause)
        if isinstance(answer, dict) and (policy := answer.get(rest_key(line))):
            group = steps[0]
            if not isinstance(group, SwimGroupV2) or not isinstance(group.steps[-1], RestStepV2):
                raise SeriesMismatch
            group.last_rest = policy
        for note in notes:
            _preserve(steps[0], note.text)
            steps[0].source_spans.append(note.span)
        aligned.append(steps)

    used_answer = False
    if header:
        index, line, count = header
        tail, dose, _ = doses[-1]
        meters = int(dose[2])
        scope = _scope(tail.text, count, meters)
        if not scope:
            used_answer = True
            scope = (
                answer.get(boundary_key(rows[0], line, tail))
                if isinstance(answer, dict) else _scope(answer, count, meters)
            )
        if not scope:
            label = _WORKOUT.match(rows[0].text).group(0).lstrip("#").strip(" :")
            raise RoundScopeUnclear(
                meters, workout=label, block=line.text.rstrip(":"), tail=tail.text
            )
        end = len(aligned) - int(scope == "after")
        children = [step for row in aligned[index:end] for step in row]
        group = _group(outer, line, count, children)
        group.steps = children
        aligned[index:end] = [[group]]
    workout.steps = [step for row in aligned for step in row]
    return used_answer


def _week_rows(source: str) -> tuple[list[_Line], list[int]]:
    rows = _lines(source)
    if not rows or not _WEEK.fullmatch(rows[0].text):
        return [], []
    starts = [i for i, row in enumerate(rows) if _WORKOUT.fullmatch(row.text)]
    if not starts or not any(
        _ROUNDS.fullmatch(row.text) or (match := _DOSE.match(row.text)) and match[1]
        for row in rows
    ):
        return [], []
    return rows, starts


def flat_series_hints(source: str) -> str:
    """Only numeric row distances from the same layout used for reconciliation."""
    rows, starts = _week_rows(source)
    if not starts or starts[0] != 1 or len(starts) > 30:
        return ""
    hints = []
    total = 0
    try:
        for start, end in zip(starts, [*starts[1:], len(rows)]):
            label = _WORKOUT.fullmatch(rows[start].text)[1]
            doses, _ = _workout_layout(rows[start:end])
            total += len(doses)
            if not doses or len(doses) > 100 or total > 1000 or len(label) > 6:
                return ""
            meters = []
            for line, dose, _ in doses:
                _check_single_dose(line, dose)
                meters.append(str(int(dose[2])))
            hints.append(f"ДЗ {int(label)}: " + ", ".join(meters))
    except SeriesMismatch:
        return ""
    return "Метры шагов в порядке строк:\n" + "\n".join(hints) + "\n"


def reconcile_series(source: str, content: InitialContent, *, answer: str | dict[str, str] = "") -> InitialContent:
    """Match only numbered Markdown homework weeks. No source or model inputs are mutated."""
    rows, starts = _week_rows(source)
    if not starts:
        return content
    if starts[0] != 1 or len(starts) != len(content.workouts):
        raise SeriesMismatch
    result = content.model_copy(deep=True)
    result.source_spans = [rows[0].span]
    for workout, start, end in zip(result.workouts, starts, [*starts[1:], len(rows)]):
        if _align_workout(workout, rows[start:end], answer) and isinstance(answer, str):
            # One reply can clarify only one boundary. Explicit endings do
            # not consume it. A second ambiguity discards the entire copy.
            answer = ""
    return InitialContent.model_validate(result.model_dump(mode="json"))
