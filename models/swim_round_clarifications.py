"""Server-owned choices for the last dose of a numbered Markdown round block."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from models.swim_import_series import (
    _DOSE, _NUMBER_WORDS, _ROUNDS, _WEEK, _WORKOUT, _lines, _scope, boundary_key,
)

_EACH = re.compile(r"\b(?:в каждом круг[еу]|после каждого круга|каждый круг|внутри (?:каждого )?круга)\b")
_AFTER = re.compile(r"\b(?:после (?:последнего круга|(?:всех )?(?:\w+ )?кругов)|вне (?:круга|кругов))\b")
_LABEL = re.compile(r"\bдз\s*№?\s*(\d+)\b")
_OTHER_TOPIC = re.compile(r"\b(?:отдых|пауз|выдох|секунд|дыхан)\w*")
_WITHDRAWAL = re.compile(
    r"\b(?:не уверен[а]?|не знаю|сомневаюсь|неясно|отменяю|отзываю|"
    r"(?:отмени(?:те)?|снимаю) (?:свой |мой )?ответ)\b"
)
_CHOICES = {"after": "один раз после всех кругов", "each": "в каждом круге"}


@dataclass(frozen=True)
class _Boundary:
    workout: str
    rounds: int
    meters: int
    tail: str

    def mentioned(self, text: str) -> bool:
        return self.tail in text or bool(re.search(rf"\b(?:последние|финальные) {self.meters} м\b", text))


def _boundaries(source: str) -> dict[str, _Boundary]:
    """Mirror the supported shape: one round header per numbered workout."""
    rows = _lines(source)
    if not rows or not _WEEK.fullmatch(rows[0].text):
        return {}
    starts = [i for i, row in enumerate(rows) if _WORKOUT.fullmatch(row.text)]
    result = {}
    for start, end in zip(starts, [*starts[1:], len(rows)]):
        body = rows[start + 1:end]
        headers = [row for row in body if _ROUNDS.fullmatch(row.text)]
        if len(headers) != 1:
            continue
        header = headers[0]
        doses = [row for row in body if row.span.start > header.span.start and _DOSE.match(row.text)]
        if len(doses) < 2:
            continue
        tail = doses[-1]
        rounds = int(_ROUNDS.fullmatch(header.text)[1])
        meters = int(_DOSE.match(tail.text)[2])
        if not _scope(tail.text, rounds, meters):
            workout = _WORKOUT.fullmatch(rows[start].text)[1]
            result[boundary_key(rows[start], header, tail)] = _Boundary(workout, rounds, meters, _normalize(tail.text))
    return result


def _normalize(text: str) -> str:
    text = " ".join(text.lower().replace("ё", "е").split())
    for n, word in enumerate(_NUMBER_WORDS, 1):
        text = re.sub(rf"\b{word}\b", str(n), text)
    return re.sub(r"\b(\d+)\s*(?:м(?:етров)?|m)\b", r"\1 м", text)


class RoundClarifications:
    """Never infer answers from assistant text, history or a proposed document."""

    def __init__(self, source: str, binding: str, previous: Any, message: str):
        self.blocks = _boundaries(source)
        self.binding = binding
        self.choices: dict[str, str] = {}
        pending = None
        if isinstance(previous, dict) and previous.get("binding") == binding:
            choices = previous.get("choices")
            expected = previous.get("pending")
            if (
                isinstance(choices, dict)
                and all(k in self.blocks and v in ("after", "each") for k, v in choices.items())
                and (expected is None or isinstance(expected, str) and expected in self.blocks)
            ):
                self.choices = choices.copy()
                pending = expected
        if self.blocks:
            self._apply(_normalize(message), pending)
        self.pending = pending if pending not in self.choices else None

    def _targets(self, text: str) -> list[str]:
        labels = set(_LABEL.findall(text))
        counts = set(re.findall(r"\b(\d+)\s+круг(?:а|ов)?\b", text))
        meters = set(re.findall(r"\b(\d+)\s*(?:м(?:етров)?|m)\b", text))
        return [
            key for key, block in self.blocks.items()
            if (not labels or labels == {block.workout})
            and (not counts or counts == {str(block.rounds)})
            and (not meters or meters == {str(block.meters)})
        ]

    def _apply(self, text: str, pending: str | None) -> None:
        if pending and re.fullmatch(r"один раз (?:как заминка )?в конце[.!]?", text):
            self.choices[pending] = "after"
            return
        each, after = _EACH.search(text), _AFTER.search(text)
        if not (each or after or _WITHDRAWAL.search(text)):
            return
        targets = self._targets(text)
        if len(targets) > 1 and pending in targets:
            targets = [pending]
        if len(targets) != 1:
            return
        key = targets[0]
        block = self.blocks[key]
        if not (each or after) and not block.mentioned(text):
            return
        if _OTHER_TOPIC.search(text) and not any(
            not _OTHER_TOPIC.search(part)
            and (_EACH.search(part) or _AFTER.search(part) or (_WITHDRAWAL.search(part) and block.mentioned(part)))
            for part in re.split(r"[.!?;]", text)
        ):
            return
        # A question or a contradiction withdraws an earlier answer for this
        # boundary. Never let the old answer turn uncertainty into a write.
        self.choices.pop(key, None)
        if (each and after) or _WITHDRAWAL.search(text) or re.search(r"\?|\b(?:или|возможно|в конце)\b", text):
            return
        text = re.sub(r"^(?:поправка|исправление|исправляю|уточнение)\s*[:,—-]\s*", "", text)
        text = re.sub(r"^(?:в )?дз\s*№?\s*\d+\s*[:,—-]?\s*", "", text)
        if choice := _scope(text, block.rounds, block.meters):
            self.choices[key] = choice

    def _question(self, question: str) -> str | None:
        text = _normalize(question)
        each, after = _EACH.search(text), _AFTER.search(text)
        if not (each or after) or _OTHER_TOPIC.search(text):
            return None
        targets = self._targets(text)
        if len(targets) != 1:
            return None
        key = targets[0]
        block = self.blocks[key]
        # A single alternative may be a confirmation of the exact last
        # dose. Do not equate another swim of the same distance with it.
        if block.mentioned(text):
            return key
        if each and after and not re.search(r"\b\d+ м\b", text) and (
            "купание" in block.tail and "купание" in text
            or re.match(r"^(?:плыть )?(?:в каждом круг[еу]|после всех кругов)\b", text)
        ):
            return key
        return None

    def answered(self, question: str) -> bool:
        return bool(self.choices) and self._question(question) in self.choices

    def snapshot(
        self, questions: list[str], *, keep_pending: bool = False,
    ) -> dict[str, Any] | None:
        pending = self._question(questions[0]) if len(questions) == 1 else None
        if keep_pending and not questions:
            pending = self.pending
        if self.choices or pending:
            return {"binding": self.binding, "choices": self.choices, "pending": pending}
        return None

    def reminder(self) -> str:
        # Only numeric source identifiers and canonical choices enter the prompt.
        return "".join(
            f"ДЗ {self.blocks[k].workout}, последние {self.blocks[k].meters} м: "
            f"{_CHOICES[v]}. Ответ уже получен, не переспрашивай.\n"
            for k, v in self.choices.items()
        )
