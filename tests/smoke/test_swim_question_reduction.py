"""One user decision per unresolved swim question, even across a retry."""

import json

import pytest

from data import swim_import_store as store
from models.swim_clarifications import SwimClarifications
from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week
from tests.smoke.test_api_swim_coach import _ask, _series_dialog, call, setup as coach_setup  # noqa: F401
from tests.smoke.test_swim_import_lifecycle import ROOT, command, setup as reparse_setup  # noqa: F401
from tests.smoke.test_swim_import_store import capture, parse


pytestmark = pytest.mark.smoke

_SOURCE = SERIES_WEEK.replace("300 м на спине", "300 м (25 м на спине + 50 м кроль)")
_HINT = "ДЗ 2, 300 м = 4 × (25 м + 50 м)"
_QUESTION = (
    "ДЗ 3, 4×400 м. 1) Считать по номерам повторов? 2) Что делать с дыханием на чётных? "
    "3) Как выбрать ритм дыхания на нечётных?"
)
_ANSWER = (
    "1) Да, по номерам повторов. 2) Оставить чётные без схемы дыхания. "
    "3) Сохранить оба варианта по исходнику, дыхание через два или три гребка на выбор."
)
_MIXED = (
    "ДЗ 1: 100 м купание один раз после всех четырёх кругов. "
    "ДЗ 2: 12×100 м, отдых 3 выдоха после каждой сотни, включая последнюю."
)
_TAIL = "В ДЗ 1, 100 м купание — в каждом круге или после всех кругов?"


def _check_result(result):
    assert result["summary"]["distance_meters"] == 6800
    first, second, third = result["document"]["workouts"]
    assert first["steps"][-1]["quantity"]["meters"] == 100
    assert second["steps"][2]["last_rest"] == "include"
    assert second["steps"][2]["steps"][1]["breaths"]["minimum"] == 3
    assert second["steps"][3]["quantity"]["meters"] == 300
    assert "25 м на спине + 50 м кроль" in second["steps"][3]["instructions"]
    assert third["steps"][2]["repeat"]["count"]["minimum"] == 4


def test_initial_parse_with_grouped_answers(coach_setup, monkeypatch):  # noqa: F811
    draft, turn, provider, parse_call = _series_dialog(coach_setup, monkeypatch, _SOURCE)
    assert _QUESTION in turn("Разобрать", _ask(_QUESTION))
    assert _TAIL in turn(_ANSWER, _ask(_TAIL))
    reply = turn(_MIXED, _ask(_QUESTION), parse_call)
    assert _QUESTION not in reply and _TAIL not in reply and "обновлён" in reply
    assert _HINT in provider.calls[0][2]
    assert _ANSWER not in provider.calls[-1][2]
    saved = store.get_draft(coach_setup[1], draft["import_id"])
    assert saved["revision"] == 1
    _check_result(saved)


def test_reparse_uses_hint_and_preserves_draft(reparse_setup):  # noqa: F811
    client, db, provider = reparse_setup
    draft = parse(db, capture(db, _SOURCE), **flat_series_week())
    url = f"{ROOT}/{draft['import_id']}/reparse"
    provider.rounds = [
        _ask(_QUESTION), _ask(_TAIL), _ask(_QUESTION, "parse_swim_import"),
        call("parse_swim_import", {"content": flat_series_week()}),
    ]
    first = client.post(url, json=command(1, message="Заново")).json()
    assert first["message"] == _QUESTION
    prompt = provider.calls[0][2].split("SOURCE_DATA_JSON")[0]
    assert _HINT in prompt and "Не переспрашивай арифметику" in prompt
    second = client.post(url, json=command(1, message=_ANSWER, chat_id=first["chat_id"])).json()
    assert second["message"] == _TAIL
    final = command(1, message=_MIXED, chat_id=first["chat_id"])
    proposal = client.post(url, json=final).json()
    _check_result(proposal)
    assert client.post(url, json=final).json() == proposal
    assert len(provider.calls) == 4
    assert store.get_draft(db, draft["import_id"]) == draft


@pytest.mark.parametrize("line", [
    "310 м (25 м А + 50 м Б)", "300 м (25–50 м А + 50 м Б)",
    "300 м (25 м А или Б + 50 м В)", "300 м (25 м А + 50 м Б) по желанию",
    "300 м (0 м А + 50 м Б)", "300 м (25 м А + 50 м Б + 25 В)",
    "300 м (25 м А + 50 м Б?)", "300 м (25 м А + 50 м Б 2х)",
    "3×300 м (25 м А + 50 м Б)", "300 м (25 м А + 50 м Б/В)",
])
def test_no_arithmetic_for_ambiguous_source(coach_setup, monkeypatch, line):  # noqa: F811
    source = SERIES_WEEK.replace("300 м на спине", line)
    _, turn, provider, _ = _series_dialog(coach_setup, monkeypatch, source)
    assert _QUESTION in turn("Разобрать", _ask(_QUESTION))
    assert "300 м =" not in provider.calls[0][2] and "310 м =" not in provider.calls[0][2]


def test_repeated_block_stops_after_retry(coach_setup, monkeypatch):  # noqa: F811
    draft, turn, provider, parse_call = _series_dialog(coach_setup, monkeypatch)
    turn("Начать", _ask(_QUESTION))
    start = len(provider.calls)
    reply = turn(_ANSWER, _ask(_QUESTION), _ask(_QUESTION), parse_call)
    assert len(provider.calls) - start == 2 and "вручную" in reply and _QUESTION not in reply
    assert store.get_draft(coach_setup[1], draft["import_id"]) == draft


def _respond(question, answer):
    initial = SwimClarifications(_SOURCE, "bound", None, "")
    previous = json.loads(json.dumps(initial.snapshot([question])))
    return SwimClarifications(_SOURCE, "bound", previous, answer)


@pytest.mark.parametrize("answer", [
    _ANSWER, _ANSWER.replace(" или три", ""),
    _ANSWER.replace("1)", "1.").replace("2)", "\n2.").replace("3)", "\n3:"),
])
def test_complete_numbered_answers(answer):
    question = 'В ДЗ №3: «4×400 м, строка „1) или 2)?“». ' + _QUESTION
    memory = _respond(question, answer)
    assert memory.answered(question)
    assert not memory.answered(question + " Нужны ли ласты?")
    assert not memory.answered(question.replace("ДЗ 3", "ДЗ 1"))
    assert not memory.answered(question.replace("4×400", "3×400"))
    assert not SwimClarifications(_SOURCE, "changed", memory.snapshot([]), "").answered(question)


@pytest.mark.parametrize("answer", [
    _ANSWER.split("3)")[0], _ANSWER.replace("2)", "1)"), _ANSWER.replace("2)", "4)"),
    _ANSWER.replace("2)", "2) Не уверен. "), _ANSWER.replace("Оставить", "Возможно оставить"),
    _ANSWER.replace("Да,", "Да и нет,"), _ANSWER.replace("Да,", "В ДЗ 1 да,"),
    _ANSWER.replace("Да,", "Для 6×50 м да,"), _ANSWER.replace("2)", "2) Или "),
    _ANSWER.replace("Сохранить оба варианта по исходнику, ", ""),
    _ANSWER.replace("Оставить чётные без схемы дыхания.", "Продолжить."),
    _ANSWER.replace("Оставить чётные без схемы дыхания.", "Отдых 60 секунд."),
    _ANSWER.replace("Оставить чётные без схемы дыхания.", "Да?"),
])
def test_do_not_silence_unclear_block(answer):
    assert not _respond(_QUESTION, answer).answered(_QUESTION)


def test_round_answer_does_not_hide_new_question():
    memory = _respond(_TAIL, "После всех кругов.")
    assert memory.answered(_TAIL)
    assert not memory.answered(_TAIL + " Нужны ласты?")


@pytest.mark.parametrize("message", [
    _MIXED, _MIXED.replace("ДЗ 1:", "ДЗ №1: 3×50 м в ластах. Последние"),
])
def test_addressed_round_and_rest_in_one_reply(message):
    memory = _respond(_TAIL, message)
    assert memory.answered(_TAIL)
    assert list(memory.rests.values()) == ["include"]
    assert "ДЗ 1, последние 100 м" in memory.rounds.reminder()


def test_neighbouring_equal_tails_and_correction():
    head = _SOURCE.split("### ДЗ 2")[0]
    source = head + head[head.index("###"):].replace("ДЗ 1", "ДЗ 2")
    first = SwimClarifications(source, "b", None, _MIXED)
    assert first.answered(_TAIL) and not first.answered(_TAIL.replace("ДЗ 1", "ДЗ 2"))
    changed = SwimClarifications(
        source, "b", first.snapshot([]), "Поправка: ДЗ 1: 100 м купание в каждом круге. ДЗ 2: 50 м легко."
    )
    assert list(changed.rounds.choices.values()) == ["each"]
    withdrawn = SwimClarifications(
        source, "b", changed.snapshot([]), "Отзываю ответ про 100 м купание в ДЗ 1. ДЗ 2: 50 м легко."
    )
    assert not withdrawn.rounds.choices


@pytest.mark.parametrize("message", [
    _MIXED.replace("ДЗ 1", "ДЗ 3"), _MIXED.replace("100 м купание", "50 м"),
    _MIXED.replace("один раз", "в каждом круге или"), _MIXED.replace("один раз", "возможно"),
    _MIXED + " ДЗ 1: 100 м купание в каждом круге.",
    _MIXED.replace("четырёх", "трёх"), _MIXED.replace("кругов.", "кругов?"),
])
def test_mixed_round_decision_requires_one_clear_target(message):
    assert not _respond(_TAIL, message).rounds.choices


def test_three_legs_and_drill_names_are_not_extra_distances(coach_setup, monkeypatch):  # noqa: F811
    source = (
        SERIES_WEEK.replace("900м кроль", "900 м ласты (50 м упражнение + 50 м ноги + 50 м кроль)")
        .replace("500 м разминка", "500 м разминка (50 м А + 25 м Б + 50 м В)")
    )
    _, turn, provider, _ = _series_dialog(coach_setup, monkeypatch, source)
    turn("Начать", _ask(_QUESTION))
    prompt = provider.calls[0][2].split("SOURCE_DATA_JSON")[0]
    assert "ДЗ 1, 900 м = 6 × (50 м + 50 м + 50 м)" in prompt
    assert "ДЗ 3, 500 м = 4 × (50 м + 25 м + 50 м)" in prompt
    assert "ДЗ 1, 100 м = 1 × (50 м + 50 м)" in prompt
    assert "ласты" not in prompt and "2+1" not in prompt


def test_different_sentence_about_pool_does_not_hide_round_answer():
    memory = _respond(_TAIL, "ДЗ 1: 100 м купание один раз после всех четырёх кругов. Для всех тренировок бассейн 25 м.")
    assert memory.answered(_TAIL)


def test_pool_and_equipment_need_two_answers():
    question = "1) Длина дорожки? 2) Нужны ласты?"
    assert _respond(question, "1) 25 м. 2) Да.").answered(question)
    assert not _respond(question, "1) 25 м.").answered(question)
    assert not _respond(question, "1) 25 или 50 м. 2) Да.").answered(question)


def test_explicit_unnumbered_series_answer_requires_all_three_decisions():
    question = "ДЗ 2: „3×300 м, кроль“. 1) Это номера повторов? 2) Что оставить у чётных? 3) Ритм на выбор?"
    numbering = "Да, это номера отрезков в серии 3×300 м. "
    odd = "На нечётных 100 м дыхание 2/2 или 3/3 и 200 м ровно, оставить выбор пловцу, как в исходнике. "
    even = "На чётных оставить без указания схемы дыхания. Кроль ровно на технику."
    assert _respond(question, numbering + odd + even).answered(question)
    for partial in (numbering + odd, odd + even, numbering + even, numbering + "Возможно " + odd + even):
        assert not _respond(question, partial).answered(question)


def test_quoted_series_header_is_context_not_another_question():
    question = (
        "ДЗ 2: „3х300 м, кроль. Нечётные дыхание 2/2 или 3/3, чётные 75 м + 75 м“. "
        "Уточните: 1) „нечётные/чётные“ — это номер 300-метрового отрезка? "
        "2) Для чётных какое дыхание на каждой части? "
        "3) „2/2 или 3/3“ — выбор на усмотрение пловца?"
    )
    reply = (
        "Да, это номера отрезков в серии 3×300 м. "
        "Внутри 1-го и 3-го по два раза (75 м дыхание 2/2 или 3/3 + 75 м дыхание 4/4 или 5/5), "
        "оставить выбор пловцу, как в исходнике. "
        "Внутри 2-го по два раза (75 м + 75 м), оставить без указания схемы дыхания."
    )
    assert _respond(question, reply).answered(question)
    assert _respond(question, _ANSWER).answered(question)
    for partial in (
        reply.replace("1-го и 3-го", "1-го"), reply.replace("3-го", "2-го"),
        reply.replace("оставить выбор", "не оставлять выбор"),
        reply.replace("300 м", "400 м"), reply + " Нет, это не номера отрезков.",
        reply + " Может, другой вариант?", reply.replace("2-го", "4-го"),
    ):
        assert not _respond(question, partial).answered(question)


def test_doubt_before_workout_is_not_a_decision():
    assert not _respond(_TAIL, "Возможно, " + _MIXED).rounds.choices
    assert not _respond(_TAIL, "Не уверен. " + _MIXED).rounds.choices


def test_numbered_decisions_need_clear_polarity():
    for reply in (
        _ANSWER.replace("Оставить чётные без схемы дыхания.", "Да."),
        _ANSWER.replace("Оставить чётные без схемы дыхания.", "Оставить и не оставлять."),
        _ANSWER.replace("Оставить чётные без схемы дыхания.", "Оставить, наверное."),
        _ANSWER.replace("Сохранить оба варианта", "Не сохранять оба варианта"),
    ):
        assert not _respond(_QUESTION, reply).answered(_QUESTION)


@pytest.mark.parametrize("reply", [
    "ДЗ 2: 300 м разминка. В ДЗ 1 последние 100 м купания выполняются один раз после всех четырёх кругов.",
    "ДЗ 1: 100 м купание один раз после всех четырёх кругов. Для ДЗ1 бассейн 25 м, для ДЗ2 бассейн 25 м.",
])
def test_explicit_tail_and_pool_lengths_in_different_workouts(reply):
    assert _respond(_TAIL, reply).answered(_TAIL)
    assert not _respond(_TAIL, reply.replace("один раз", "не один раз")).answered(_TAIL)


def test_mixed_distances_cannot_override_a_conflicting_round_count():
    reply = "ДЗ 1: 3 круга. 100 м купание после всех кругов. Для всех тренировок бассейн 25 м."
    assert not _respond(_TAIL, reply).rounds.choices


def test_numbered_scope_and_withdrawal():
    assert not _respond(_QUESTION, _ANSWER.replace("оба варианта", "оба варианта для чётных")).answered(_QUESTION)
    memory = _respond(_QUESTION, _ANSWER)
    state = json.loads(json.dumps(memory.snapshot([])))
    cancelled = SwimClarifications(_SOURCE, "bound", state, "Отзываю ответ про дыхание в ДЗ 3.")
    assert not cancelled.answered(_QUESTION)
    incomplete = "1) Нужны ласты? 2) Уточните упражнение."
    assert not _respond(incomplete, "1) Да.").answered(incomplete)


def test_rest_policy_does_not_borrow_a_different_numbered_reply():
    question = "1) В ДЗ 2, 12×100 м нужен отдых? 2) Что делать с дыханием?"
    reply = "1) Да. 2) Сохранить дыхание через два гребка, включая последний."
    assert not _respond(question, reply).rests
    explicit = "1) В ДЗ 2, 12×100 м отдыхать и после последнего? 2) Что делать с дыханием?"
    answer = "1) Только между повторами. 2) Сохранить дыхание через два гребка, включая последний."
    memory = _respond(explicit, answer)
    assert list(memory.rests.values()) == ["omit"]
    assert memory.answered(explicit)


_ROUND_POOL = f"1) {_TAIL} 2) Длина дорожки?"


def _next(memory, message, questions=()):
    state = json.loads(json.dumps(memory.snapshot(list(questions))))
    return SwimClarifications(_SOURCE, "bound", state, message)


@pytest.mark.parametrize("reply", ["После всех кругов.", "Один раз как заминка в конце."])
def test_numbered_round_choice_and_pool_are_independent(reply):
    memory = _respond(_ROUND_POOL, f"1) {reply} 2) 25 м.")
    assert list(memory.rounds.choices.values()) == ["after"]
    assert memory.answered(_ROUND_POOL) and memory.answered(_TAIL)
    withdrawn = _next(memory, "Отзываю ответ про 100 м купание в ДЗ 1.")
    assert not withdrawn.answered(_TAIL)
    assert not withdrawn.answered(_ROUND_POOL) and not withdrawn.history([])
    changed = _next(memory, "Поправка: в каждом круге.")
    assert list(changed.rounds.choices.values()) == ["each"]
    assert not changed.answered(_ROUND_POOL) and not changed.history([])


@pytest.mark.parametrize("reply", [
    "1) Да. 2) 25 м.", "1) В ДЗ 2 после всех кругов. 2) 25 м.",
    "1) После всех трёх кругов. 2) 25 м.", "1) В каждом круге или после всех кругов. 2) 25 м.",
    "1) Да. 2) ДЗ 1: 100 м купание после всех кругов. Бассейн 25 м.",
])
def test_numbered_round_requires_a_fresh_matching_choice(reply):
    old = _respond(_TAIL, "В каждом круге.")
    assert not _next(old, reply, [_ROUND_POOL]).answered(_ROUND_POOL)
    assert not _respond(_ROUND_POOL, reply).rounds.choices


def test_numbered_rounds_with_identical_tails_are_bound_per_question():
    head = _SOURCE.split("### ДЗ 2")[0]
    source = head + head[head.index("###"):].replace("ДЗ 1", "ДЗ 2")
    question = f"1) {_TAIL} 2) {_TAIL.replace('ДЗ 1', 'ДЗ 2')}"
    reply = "1) После всех кругов. 2) В каждом круге."
    memory = SwimClarifications(source, "b", {"binding": "b", "question": question}, reply)
    assert memory.answered(question)
    assert list(memory.rounds.choices.values()) == ["after", "each"]
    conflict = _respond(f"1) {_TAIL} 2) {_TAIL}", reply)
    assert not conflict.rounds.choices and not conflict.answers


def test_numbered_withdrawal_reopens_only_the_addressed_round():
    head = _SOURCE.split("### ДЗ 2")[0]
    source = head + head[head.index("###"):].replace("ДЗ 1", "ДЗ 2")
    other = _TAIL.replace("ДЗ 1", "ДЗ 2")
    first = SwimClarifications(source, "b", None, "ДЗ 2: 100 м купание в каждом круге.")
    memory = SwimClarifications(source, "b", first.snapshot([_ROUND_POOL]), "1) После всех кругов. 2) 25 м.")
    assert memory.answered(_ROUND_POOL) and memory.answered(other)
    question = f"1) {_TAIL} 2) Нужны ласты?"
    state = json.loads(json.dumps(memory.snapshot([question])))
    withdrawn = SwimClarifications(source, "b", state, "1) Отзываю ответ про 100 м купание в ДЗ 1. 2) Да.")
    assert not withdrawn.answered(_TAIL) and withdrawn.answered(other)
    assert not withdrawn.answered(_ROUND_POOL) and not withdrawn.history([])
    assert not withdrawn.answered(question)
    unsure = SwimClarifications(source, "b", state, "1) Возможно, в каждом круге. 2) Да.")
    assert not unsure.answered(question) and unsure.answered(other)


def test_withdrawal_matches_one_numbered_workout_and_dose_together():
    question = "1) ДЗ 1, 4×100 м, оставить дыхание? 2) ДЗ 2, 6×50 м, оставить дыхание?"
    memory = _respond(question, "1) Да. 2) Нет.")
    assert memory.answered(question)
    unrelated = _next(memory, "Отзываю ответ про дыхание в ДЗ 2, 4×100 м.")
    assert unrelated.answered(question) and unrelated.history([])
    withdrawn = _next(memory, "Отзываю ответ про дыхание в ДЗ 1, 4×100 м.")
    assert not withdrawn.answered(question) and not withdrawn.history([])


def test_withdrawal_matches_one_numbered_rest_policy():
    question = "1) ДЗ 2, 12×100 м, отдых после последнего? 2) ДЗ 3, 6×50 м, отдых после последнего?"
    memory = _respond(question, "1) Только между повторами. 2) Включая последний.")
    assert memory.answered(question)
    withdrawn = _next(memory, "Отзываю ответ об отдыхе в ДЗ 2, 12×100 м.")
    assert not withdrawn.answered(question) and not withdrawn.history([])
    assert list(withdrawn.rests.values()) == ["unspecified", "include"]
