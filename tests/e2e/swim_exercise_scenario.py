"""Anonymous exercise references for the isolated Coach journeys."""

import json

from tests.smoke._swim_import_fixtures import meters

INITIAL = "Бассейн 25 м. 100 м СЕВЕРНЫЙ МАЯК"
REPARSE = "Бассейн 25 м. 100 м Южный маяк"


def content(source, exercise):
    return {
        "title": "Проверка техники",
        "source_spans": [{"start": 0, "end": len(source)}],
        "workouts": [{
            "id": "pool", "title": "Техника", "environment": "pool",
            "pool_length_meters": 25, "steps": [meters("drill", 100)],
        }],
        "exercise_references": [{
            "node_id": "drill", "exercise_id": exercise["exercise_id"], "revision": exercise["revision"],
        }],
    }


def respond(source, messages):
    if messages[-1]["role"] == "tool":
        return {"text": "", "tool_calls": []}
    first = messages[0]["content"]
    hints = json.loads(first).get("swim_exercises", []) if first.startswith("{") else []
    if len(hints) == 1 and hints[0].get("instructions") == "Мягкий вход руки":
        name = "parse_swim_import"
        args = {"content": content(source, hints[0])}
    else:
        name = "ask_swim_import_question"
        args = {"question": "Что означает маяк?"}
    return {"text": "", "tool_calls": [{"id": "technique", "name": name, "arguments": args}]}
