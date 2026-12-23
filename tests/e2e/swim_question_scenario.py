"""A provider that asks for missing arithmetic and repeats a closed block."""

from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

SOURCE = (
    SERIES_WEEK.replace("Неделя 86", "Неделя 84")
    .replace("• 300 м на спине", "• 300 м (25 м на спине + 50 м кроль)")
    .replace("Нечётные 150м дыхание 2\\2", "Нечётные 150м дыхание 2\\2 или 3\\3")
)
CYCLE = "ДЗ 2, 300 м = 4 × (25 м + 50 м)"
ARITHMETIC = "Сколько циклов в задании на 300 м?"
QUESTION = (
    "ДЗ 3, 4×400 м. 1) Считать по номерам повторов? 2) Что делать с дыханием на чётных? "
    "3) Как выбрать ритм дыхания на нечётных?"
)
PARTIAL = "1) Да, по номерам повторов."
COMPLETE = (
    PARTIAL + " 2) Оставить чётные без схемы дыхания. "
    "3) Сохранить оба варианта по исходнику, дыхание через два или три гребка на выбор."
)
ROUND = "ДЗ 1, 100 м купание плыть в каждом круге или после всех кругов?"
DECISIONS = (
    "ДЗ 1: 100 м купание один раз после всех четырёх кругов. "
    "ДЗ 2: 12×100 м, отдых 3 выдоха после каждой сотни, включая последнюю."
)


def respond(messages, system_prompt):
    if messages[-1]["role"] == "tool":
        return {"text": "", "tool_calls": []}
    message = messages[-1]["content"]
    if message.startswith("Разбери"):
        question = QUESTION if CYCLE in system_prompt else ARITHMETIC
    elif message == COMPLETE:
        question = ROUND
    elif message in (PARTIAL, DECISIONS):
        question = QUESTION
    else:
        # Only the existing single recovery attempt may reach the final parse.
        assert messages[-2]["role"] == "assistant" and messages[-3]["content"] == DECISIONS
        question = None
    name = "ask_swim_import_question" if question else "parse_swim_import"
    args = {"question": question} if question else {"content": flat_series_week()}
    return {"text": "", "tool_calls": [{"id": "clarify", "name": name, "arguments": args}]}
