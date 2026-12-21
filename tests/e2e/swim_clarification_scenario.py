"""An isolated coaching dialogue. The provider omits the final rest choice."""

from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

SOURCE = SERIES_WEEK.replace("Неделя 86", "Неделя 85")
BREATHING = "В ДЗ 3, 4×400 м, как учитывать дыхание в нечётных и чётных повторах?"
INSTRUCTION = "Оставь указания о дыхании в инструкции к серии без отдельных шагов."
ROUNDS = "В ДЗ 1 последние 100 м плыть в каждом круге или после всех кругов?"
COOLDOWN = "Один раз после всех кругов."
REST = "ДЗ 2, 12×100 м — нужен ли отдых после последнего повтора?"
INCLUDE = "ДЗ 2, 12×100 м — отдых 3 выдоха после каждой сотни, включая последнюю."
OMIT = "ДЗ 2, 12×100 м — отдых 3 выдоха только между повторами."


def respond(messages):
    """Repeat an answered question in the initial parse. Omit it on reparse."""
    if messages[-1]["role"] == "tool":
        return {"text": "", "tool_calls": []}
    message = messages[-1]["content"]
    if message.startswith("Разбери"):
        question = BREATHING
    else:
        question = {INSTRUCTION: ROUNDS, COOLDOWN: REST, INCLUDE: BREATHING}.get(message)
    tool = "ask_swim_import_question" if question and message != INCLUDE else "parse_swim_import"
    args = {"question": question} if question else {"content": flat_series_week()}
    return {"text": "", "tool_calls": [{"id": "test-call", "name": tool, "arguments": args}]}
