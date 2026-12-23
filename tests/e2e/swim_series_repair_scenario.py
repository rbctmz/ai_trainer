"""Simulate a series total where the server expects metres for one repeat."""

from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

SOURCES = tuple(
    SERIES_WEEK.replace("Неделя 86", f"Неделя {week}").replace("900м кроль", "900м ноги с доской в ластах")
    for week in (81, 82)
)
QUESTION = "ДЗ 1, 100 м купание — в каждом круге или после всех кругов?"
ANSWER = (
    "ДЗ 1: 100 м купание один раз после всех четырёх кругов. "
    "ДЗ 2: 12×100 м, отдых 3 выдоха после каждой сотни, включая последнюю."
)


def respond(source, messages, system_prompt):
    if messages[-1]["role"] == "tool":
        return {"text": "", "tool_calls": []}
    if messages[-1]["content"].startswith("Разбери"):
        return {"text": "", "tool_calls": [{
            "id": "boundary", "name": "ask_swim_import_question", "arguments": {"question": QUESTION},
        }]}
    content = flat_series_week()
    first, second, _ = content["workouts"]
    steps = first["steps"]
    steps.extend(steps.pop()["steps"])
    steps[1]["equipment"] = ["kickboard", "fins"]
    recovery = "SWIM_SERIES_FLAT_RETRY" in system_prompt.split("SOURCE_DATA_JSON", 1)[0]
    if not recovery or source == SOURCES[1]:
        second["steps"][2]["quantity"]["meters"] = 1200
    return {"text": "", "tool_calls": [{
        "id": "retry" if recovery else "first", "name": "parse_swim_import", "arguments": {"content": content},
    }]}
