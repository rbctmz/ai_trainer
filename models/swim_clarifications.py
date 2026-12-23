"""Private answers for one Coach import. Only source-bound choices affect structure."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from models.swim_import_series import _DOSE, _REST, _WORKOUT, _lines, rest_key
from models.swim_program import canonical_json
from models.swim_round_clarifications import RoundClarifications, _LABEL, _WITHDRAWAL


_LIMIT = 16
_SERIES = re.compile(r"(?<!\d)(\d{1,3})\s*[xх×]\s*(\d{1,6})(?!\d)", re.I)
_POLITE = re.compile(r"^(?:уточните|подскажите|скажите)(?:,? пожалуйста)?[\s,:—-]+")
_UNSURE = re.compile(r"\?|\b(?:или|возможно|наверное|может быть|не помню|не уверен[а]?|не ?понятно|не могу сказать)\b")
_RETRY = re.compile(r"^(?:продолжи(?:ть)?|повтори(?:те)?|разбери|заново|пропусти|дальше|спасибо|понятно)\b")
_CORRECTION = re.compile(r"^(?:исправляю|поправка|исправление)\b")
_POOL = re.compile(r"\b(?:длин\w* (?:дорожки|бассейна)|(?:дорожк|бассейн)\w* (?:25|50))\b")
_BREATHING = re.compile(r"\bдыхан\w*")
_ROUNDS_TOPIC = re.compile(r"\bкруг(?:а|е|у|ов|и)?\b")
_REST_TOPIC = re.compile(r"\b(?:отдых|пауз|выдох|секунд)\w*")
_INCLUDE = re.compile(r"\b(?:включая (?:и )?последн\w*|(?:и )?после последнего|в конце тоже)\b")
_OMIT = re.compile(
    r"\b(?:только между|кроме последнего|без (?:паузы|отдыха) после последнего|"
    r"не включая последн\w*|не после последнего|после последнего(?: (?:повтора|отрезка))? "
    r"(?:(?:отдыхать|отдых|пауза) )?(?:не (?:нуж\w*|надо|делать|отдыхать|будет)|без отдыха|нет))\b"
)
_AMOUNT = re.compile(r"\b(\d+)\s*(?:глубоких )?(выдох\w*|секунд\w*|сек|с)\b")


def _normalize(text: str) -> str:
    text = " ".join(text.casefold().replace("ё", "е").split())
    text = _SERIES.sub(r"\1×\2", text)
    return re.sub(r"(\d)\s*(?:м(?:етров)?|m)\b", r"\1 м", text)


def _key(question: str) -> str:
    """Compare formatting only. Keep the workout, doses and wording intact."""
    return _POLITE.sub("", _normalize(question)).strip(" .!?")


def _length(text: str) -> bool:
    return len(set(re.findall(r"(?<![\d×])(\d{1,3}(?:[.,]\d+)?)\s*(?:м\b|$|[.!])", text))) == 1


def _different_topic(question: str, reply: str) -> bool:
    # A short contextual answer may not name any topic. An explicit answer
    # about another subject cannot resolve this question.
    topics = (_POOL, _BREATHING, _ROUNDS_TOPIC, _REST_TOPIC)
    mentioned = [topic for topic in topics if topic.search(reply)]
    return bool(mentioned) and not any(topic.search(question) for topic in mentioned)


def _explicit(text: str) -> bool:
    return bool(re.search(r"\w", text)) and not any(
        p.search(text) for p in (_WITHDRAWAL, _UNSURE, _RETRY)
    )


_NUMBER = re.compile(r"(?<!\S)([0-9]{1,3})[).:](?=\s|$)")
_QUOTES = {"«": "»", "„": "“", "“": "”", '"': '"'}
_KEEP_BOTH = re.compile(
    r"\b(?:остав\w*|сохран\w*) (?:оба варианта|обе схемы|выбор (?:пловцу|за пловцом)|варианты)\b"
)
_NUMBERS = re.compile(r"\bномер\w* (?:\d+-метров\w* )?(?:отрезк|повтор)\w*")
_EVEN = re.compile(r"\bчетн\w*")
_ODD = re.compile(r"\bнечетн\w*")


def _list_parts(text: str) -> tuple[str, list[str]]:
    """Only top-level list markers count. Preserve quoted workout and series IDs."""
    closing = []
    masked = []
    for char in text:
        if closing and closing[-1] == char:
            closing.pop()
        elif char in _QUOTES:
            closing.append(_QUOTES[char])
        masked.append("_" if closing and char in ").:?" else char)
    visible = "".join(masked)
    markers = [
        match for match in _NUMBER.finditer(visible)
        if not re.search(r"\bдз\s*№?\s*$", visible[:match.start()])
    ]
    if not markers:
        return text, []
    if closing or any(m[1] != str(i) for i, m in enumerate(markers, 1)):
        return "", []
    ends = [m.start() for m in markers[1:]] + [len(visible)]
    return visible[:markers[0].start()], [visible[m.end():end].strip() for m, end in zip(markers, ends)]


def _scopes(question: str) -> list[str]:
    """Keep the workout, series and topic of each item together."""
    header, parts = _list_parts(question)
    return [header + part for part in parts] if len(parts) > 1 else [question]


def _same_ids(question: str, answer: str) -> bool:
    for pattern in (_LABEL, _SERIES):
        asked, given = set(pattern.findall(question)), set(pattern.findall(answer))
        if asked and given and asked != given:
            return False
    return True


def _decision(reply: str) -> bool:
    if re.search(r"\bне (?:остав|сохран)|\b(?:вроде|вероятно|кажется|пожалуй|либо)\b", reply):
        return False
    if re.search(r"\bда\b", reply) and re.search(r"\bнет\b", reply):
        return False
    if _KEEP_BOTH.search(reply) and _BREATHING.search(reply):
        # A retained list of breathing rhythms is a decision, not uncertainty.
        reply = re.sub(r"\b(\d+|два|три|четыре) или (?=\d+|два\b|три\b|четыре\b)", r"\1 и ", reply)
    return _explicit(reply)


def _explicit_part(question: str, reply: str) -> bool:
    if not _decision(reply):
        return False
    if _POOL.search(question):
        return _length(reply) and not _different_topic(question, reply)
    if _REST_TOPIC.search(question) and _policy(reply):
        return not _different_topic(question, reply)
    if (_EVEN.search(question) and _ODD.search(reply)) or (_ODD.search(question) and _EVEN.search(reply)):
        return False
    if _KEEP_BOTH.search(reply) and re.search(r"\b(?:ритм|дыхан|выбор)\w*", question):
        return True
    if _different_topic(question, reply):
        return False
    if re.fullmatch(r"(?:да|нет)[.!]?", reply) and re.search(r"\b(?:что|как|како\w*|сколько)\b", question):
        return False
    return bool(re.search(
        r"\b(?:да|нет|остав\w*|сохран\w*|счита\w*|использ\w*|запис\w*|"
        r"не (?:добавл|допис|додумыв)\w*|без (?:схемы|указания)|по исходнику)\b", reply
    ))


def _series_reply(header: str, questions: list[str], text: str) -> bool:
    """Without matching numbers require all three distinct series decisions."""
    if not (len(questions) == 3 and _NUMBERS.search(questions[0]) and _EVEN.search(questions[1])
            and re.search(r"\b(?:ритм|дыхан|выбор)\w*", questions[2]) and _decision(text)):
        return False
    doses = set(_SERIES.findall(header))
    if len(doses) != 1 or set(_SERIES.findall(text)) != doses:
        return False
    count = int(next(iter(doses))[0])

    def assigned(sentence: str, odd: bool) -> bool:
        numbers = {int(n) for n in re.findall(r"\b(\d{1,3})-го\b", sentence)}
        if numbers:
            return numbers == set(range(1 if odd else 2, count + 1, 2))
        return bool((_ODD if odd else _EVEN).search(sentence))

    sentences = [s.strip() for s in re.split(r"[.!;]", text) if s.strip()]
    return (
        any(s.startswith("да") and _NUMBERS.search(s) for s in sentences)
        and any(assigned(s, True) and _KEEP_BOTH.search(s) and _BREATHING.search(s) for s in sentences)
        and any(assigned(s, False) and "без" in s and _BREATHING.search(s) for s in sentences)
    )


@dataclass(frozen=True)
class _Series:
    workout: str
    dose: tuple[str, str]
    amount: str
    breaths: bool


def _rest_series(source: str) -> dict[str, _Series]:
    result = {}
    workout = None
    for line in _lines(source):
        if header := _WORKOUT.fullmatch(line.text):
            workout = header[1]
        elif workout and (dose := _DOSE.match(line.text)) and dose[1]:
            if rest := _REST.search(line.text, dose.end()):
                result[rest_key(line)] = _Series(
                    workout, dose.groups(), rest["amount"], rest["unit"].lower().startswith("выдох")
                )
    return result


def _policy(text: str) -> str | None:
    omit = _OMIT.search(text)
    include = _INCLUDE.search(_OMIT.sub("", text))
    if bool(omit) == bool(include):
        return None
    return "omit" if omit else "include"


class SwimClarifications:
    """Bounded server state. Never reconstruct decisions from unbound history."""

    def __init__(self, source: str, binding: str, previous: Any, message: str):
        self.rounds = RoundClarifications(source, binding, previous)
        self.answers: dict[str, tuple[str, str]] = {}
        self.rests: dict[str, str] = {}
        self.series = _rest_series(source)
        self.pending = ""
        self.history_size = 0
        if not source:
            return
        if isinstance(previous, dict) and previous.get("binding") == binding:
            self._restore(previous)
        self._apply(message.strip())

    def _restore(self, previous: dict[str, Any]) -> None:
        pending = previous.get("question")
        if isinstance(pending, str) and len(pending) <= 500:
            self.pending = pending
        history_size = previous.get("history_size")
        if type(history_size) is int and 0 < history_size <= _LIMIT:
            self.history_size = history_size
        answers = previous.get("answers")
        if isinstance(answers, list):
            for pair in answers[-_LIMIT:]:
                if (isinstance(pair, list) and len(pair) == 2
                        and isinstance(pair[0], str) and 0 < len(pair[0]) <= 500
                        and isinstance(pair[1], str) and 0 < len(pair[1]) <= 1000):
                    self.answers[_key(pair[0])] = (pair[0], pair[1])
        rests = previous.get("rests")
        if isinstance(rests, dict) and len(rests) <= _LIMIT:
            self.rests = {k: v for k, v in rests.items() if k in self.series and v in ("include", "omit", "unspecified")}

    def _target(self, text: str, pending: str = "") -> str | None:
        labels = set(_LABEL.findall(text))
        doses = set(_SERIES.findall(text))
        if pending and _REST_TOPIC.search(pending):
            asked_doses = set(_SERIES.findall(pending))
            asked_labels = set(_LABEL.findall(pending))
            if not doses:
                if labels and asked_labels and labels != asked_labels:
                    return None
                doses = asked_doses
            if doses == asked_doses and not labels:
                labels = asked_labels
        if len(doses) != 1 or len(labels) > 1:
            return None
        matches = [
            k for k, line in self.series.items()
            if line.dose in doses and (not labels or line.workout in labels)
        ]
        return matches[0] if len(matches) == 1 else None

    def _apply_rest(self, text: str, pending: str) -> None:
        # A long reply can describe more than one workout. Do not bind a
        # decision in one section to an equally long series in another.
        parts = re.split(r"(?=\bдз\s*№?\s*\d)", text) if len(_LABEL.findall(text)) > 1 else [text]
        for part in parts:
            if not (_INCLUDE.search(part) or _OMIT.search(part) or _WITHDRAWAL.search(part)):
                continue
            if not (_REST_TOPIC.search(part) or _REST_TOPIC.search(pending)):
                continue
            key = self._target(part, pending)
            if not key:
                continue
            # A withdrawn choice must also override a stale policy echoed by
            # the provider in a later parse. The original pause still exists.
            self.rests[key] = "unspecified"
            for q in list(self.answers):
                if any(_REST_TOPIC.search(item) and self._target(item) == key for item in _scopes(q)):
                    del self.answers[q]
            line = self.series[key]
            if any(
                n != line.amount or unit.startswith("выдох") != line.breaths
                for n, unit in _AMOUNT.findall(part)
            ):
                continue
            if _explicit(part) and (policy := _policy(part)):
                self.rests[key] = policy

    def _correct(self, text: str, message: str) -> None:
        # A correction addresses an existing answer, not the next question.
        # Structural rest choices are already handled by _apply_rest.
        labels = set(_LABEL.findall(text))
        doses = set(_SERIES.findall(text))

        def matches_item(item: str, grouped: bool) -> bool:
            if labels and set(_LABEL.findall(item)) != labels:
                return False
            if doses and set(_SERIES.findall(item)) != doses:
                return False
            return bool(item in text or (_POOL.search(text) and _POOL.search(item)) or (
                (doses or (labels and grouped)) and _BREATHING.search(text) and _BREATHING.search(item)
            ))

        matches = [
            key for key in self.answers if any(matches_item(item, "?" in key) for item in _scopes(key))
        ]
        if len(matches) == 1:
            key = matches[0]
            question, _ = self.answers.pop(key)
            if question.count("?") > 1:
                return  # A single correction cannot confirm the rest of a block.
            if not _explicit(text) or len(message) > 1000 or _different_topic(key, text):
                return
            if not _POOL.search(key) or _length(text):
                self.answers[key] = (question, message)

    def _apply_list(self, header: str, questions: list[str], text: str) -> bool:
        prefix, replies = _list_parts(text) if len(text) <= 1000 else ("", [])
        valid = len(questions) >= 2 and "?" not in header and all(q.count("?") == 1 for q in questions)
        if not valid or len(questions) != len(replies) or prefix.strip():
            # Only self-contained choices may survive a missing list mapping.
            if prefix and not replies:
                self.rounds.apply_message(text)
                self._apply_rest(text, "")
            return bool(
                valid and prefix and not replies and _same_ids(header, text) and _series_reply(header, questions, text)
            )
        # Never borrow a different item's rest policy, even when only one
        # of the questions names a repeated distance.
        rounds = []
        other = []
        for question, reply in zip(questions, replies):
            scoped = header + question
            if not _same_ids(scoped, reply):
                return False
            if key := self.rounds._question(scoped):
                # The round classifier clears a withdrawn choice and keeps the list open.
                withdrawn = _WITHDRAWAL.search(reply) and not _different_topic(scoped, reply)
                if not withdrawn and not _decision(reply):
                    return False
                rounds.append((key, reply))
            else:
                self._apply_rest(reply, scoped)
                other.append((question, reply))
        if not self.rounds.apply_numbered(rounds):
            return False
        for question, reply in other:
            scoped = header + question
            if not _explicit_part(question, reply):
                return False
            if _REST_TOPIC.search(scoped) and ("последн" in scoped or _OMIT.search(scoped)):
                if self.rests.get(self._target(scoped)) not in ("include", "omit"):
                    return False
        return True

    def _apply(self, message: str) -> None:
        text = _normalize(message)
        pending = _normalize(self.pending)
        header, questions = _list_parts(pending)
        grouped = pending.count("?") > 1 or len(questions) > 1
        previous = self.rounds.choices.copy()
        if grouped:
            complete = self._apply_list(header, questions, text)
        else:
            self.rounds.apply_message(message)
            self._apply_rest(text, pending)
        changed = {key for key, value in previous.items() if self.rounds.choices.get(key) != value}
        if changed:
            for key in list(self.answers):
                if any(self.rounds._question(item) in changed for item in _scopes(key)):
                    del self.answers[key]
        if _CORRECTION.search(text) or _WITHDRAWAL.search(text):
            self._correct(text, message)
            return
        if not pending or len(message) > 1000:
            return
        if grouped and not complete:
            return
        if not grouped:
            if not _explicit(text) or _different_topic(pending, text) or not _same_ids(pending, text):
                return
            if _POOL.search(pending) and not _length(text):
                return
            if self.rounds._question(self.pending):
                return  # Round scope has a stricter, source-aware classifier.
            if _REST_TOPIC.search(pending) and ("последн" in pending or _OMIT.search(pending)):
                if self.rests.get(self._target(pending)) not in ("include", "omit"):
                    return
        self.answers[_key(pending)] = (self.pending, message)
        self.pending = ""

    def answered(self, question: str) -> bool:
        return self.rounds.answered(question) or _key(question) in self.answers

    def history(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Provider history is limited to this verified import. User text and
        # model questions are data in a user message, never system directives.
        history = messages[-self.history_size:] if self.history_size else []
        if self.answers:
            history = [{"role": "user", "content": canonical_json({
                "Ответы на предыдущие вопросы": list(self.answers.values())[-_LIMIT:],
            })}, *history]
        return history

    def snapshot(self, questions: list[str], *, keep_pending: bool = False) -> dict[str, Any]:
        state = self.rounds.snapshot(questions, keep_pending=keep_pending)
        if state is None:
            state = {"binding": self.rounds.binding}
        if len(questions) == 1 and len(questions[0]) <= 500:
            state["question"] = questions[0]
        elif keep_pending and not questions:
            state["question"] = self.pending
        state["history_size"] = min(_LIMIT, self.history_size + 2)
        state["answers"] = list(self.answers.values())[-_LIMIT:]
        state["rests"] = dict(list(self.rests.items())[-_LIMIT:])
        return state
