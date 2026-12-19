"""Bounded native Coach authority over a retained source, without model calls."""

from copy import deepcopy
import json
from uuid import uuid4

import pytest

from data.database import Database
from data import swim_import_store as drafts
from data import swim_program_store as library
from models.swim_coach_tools import SwimCoachTools
from tests.smoke.test_swim_import_store import capture, content, parse
from models.ai_coach_runtime import run_native_tool_loop

pytestmark = pytest.mark.smoke


def adapter(db, draft):
    return SwimCoachTools(
        db,
        import_id=draft["import_id"],
        expected_revision=draft["revision"],
        request_id=str(uuid4()),
    )


def test_source_and_actor_cannot_be_model_arguments_and_no_save_authority(tmp_path):
    db = Database(str(tmp_path / "authority.sqlite"))
    empty = capture(db)
    tools = adapter(db, empty)
    for forbidden in (
        "confirm_preview",
        "save_swim_program",
        "propose_plan_build",
        "create_plan_constraint",
        "prepare_swim_import",
    ):
        assert not tools.execute_tool(forbidden)["success"]
    for extra in (
        {"source_text": "PRIVATE_CANARY"},
        {"import_id": str(uuid4())},
        {"actor": "user"},
    ):
        result = tools.execute_tool("parse_swim_import", content=content(), **extra)
        assert not result["success"] and "PRIVATE_CANARY" not in str(result)
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert library.list_programs(db) == []


def test_initial_parse_and_one_pause_edit_use_same_persisted_draft(tmp_path):
    db = Database(str(tmp_path / "edit.sqlite"))
    empty = capture(db)
    raw = content()
    raw["workouts"][0]["steps"].append(
        {
            "kind": "rest",
            "id": "pause",
            "mode": "approximate",
            "seconds": {"minimum": 60, "maximum": 70},
        }
    )
    tools = adapter(db, empty)
    result = tools.execute_tool("parse_swim_import", content=raw)
    assert result["success"] and result["result"]["revision"] == 1
    first = drafts.get_draft(db, empty["import_id"])
    assert first["actor"] == "coach"
    assert tools.execute_tool("parse_swim_import", content=raw) == result
    refused = tools.execute_tool(
        "patch_swim_import",
        operation={"op": "set_title", "title": "Unexpected second write"},
    )
    assert not refused["success"] and refused["error"] == "swim_coach_mutation_limit"
    tools = adapter(db, first)
    old = deepcopy(first["document"])
    operation = {
        "op": "set_rest",
        "node_id": "pause",
        "mode": "open",
        "breaths": {"minimum": 3, "maximum": 4},
    }
    changed = tools.execute_tool("patch_swim_import", operation=operation)
    assert changed["success"] and changed["result"]["revision"] == 2
    expected = deepcopy(old)
    expected["workouts"][0]["steps"][-1].update(
        mode="open", seconds=None, breaths={"minimum": 3, "maximum": 4}
    )
    assert drafts.get_draft(db, empty["import_id"])["document"] == expected
    assert library.list_programs(db) == []


def test_human_ack_invalid_args_and_stale_write_fail_safely(tmp_path):
    db = Database(str(tmp_path / "fail.sqlite"))
    empty = capture(db)
    tools = adapter(db, empty)
    for kwargs in ({}, {"content": {"PRIVATE_CANARY": "secret"}}):
        result = tools.execute_tool("parse_swim_import", **kwargs)
        assert not result["success"] and "PRIVATE_CANARY" not in str(result)
    first = parse(db, empty)
    result = tools.execute_tool("parse_swim_import", content=content())
    assert not result["success"] and result["error"] == "swim_import_stale"
    assert drafts.get_draft(db, empty["import_id"]) == first
    tools = adapter(db, first)
    result = tools.execute_tool(
        "patch_swim_import",
        operation={
            "op": "acknowledge_source",
            "span": {"start": 0, "end": 1},
            "reason": "Model cannot acknowledge",
        },
    )
    assert not result["success"]


def test_tool_schema_has_all_refs_and_excludes_context_and_human_operations(tmp_path):
    db = Database(str(tmp_path / "schemas.sqlite"))
    tools = adapter(db, capture(db))
    schemas = tools.get_tool_schemas()
    assert {s["name"] for s in schemas} == {
        "get_swim_import",
        "search_swim_exercises",
        "get_swim_exercise",
        "get_swim_program",
        "parse_swim_import",
        "patch_swim_import",
        "ask_swim_import_question",
    }
    for schema in schemas:
        root = schema["parameters"]
        assert (
            not {"source_text", "import_id", "actor", "request_id", "expected_revision"}
            & root.get("properties", {}).keys()
        )
        def walk(value):
            if isinstance(value, dict):
                if "$ref" in value:
                    target = root
                    for token in value["$ref"].split("/")[1:]:
                        target = target[token.replace("~1", "/").replace("~0", "~")]
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(root)
        assert "acknowledge_source" not in str(root)


def test_system_prompt_guides_distance_series_and_round_notes(tmp_path):
    db = Database(str(tmp_path / "series-prompt.sqlite"))
    instructions = adapter(db, capture(db)).system_prompt().split(
        "\nSOURCE_DATA_JSON\n", 1
    )[0]
    assert "3х50м" in instructions
    assert "repeat.kind=count" in instructions
    assert "quantity=attempts" in instructions
    assert "нечётные/чётные" in instructions
    assert "instructions этой серии" in instructions


def test_actual_native_loop_carries_nested_content_under_source_prompt(tmp_path):
    db = Database(str(tmp_path / "native.sqlite"))
    empty = capture(db)
    tools = adapter(db, empty)

    class Provider:
        def __init__(self):
            self.calls = []

        def generate_with_tools(self, messages, schemas, *, system_prompt):
            self.calls.append((deepcopy(messages), deepcopy(schemas), system_prompt))
            if len(self.calls) == 1:
                return {
                    "text": "",
                    "tool_calls": [
                        {
                            "id": "call1",
                            "name": "parse_swim_import",
                            "arguments": {"content": content()},
                        }
                    ],
                }
            return {"text": "SAVED AND SENT", "tool_calls": []}

    provider = Provider()
    text, results = run_native_tool_loop(
        provider,
        tools,
        "Interpret source",
        [],
        lambda name, value: str(value),
        system_prompt_override=tools.system_prompt(),
    )
    assert (
        text == "SAVED AND SENT"
    )  # Runtime text is untrusted; HTTP rendering is tested separately.
    assert len(results) == 1 and results[0]["success"]
    assert len(provider.calls) == 2
    prompt_data = json.loads(provider.calls[0][2].split("\nSOURCE_DATA_JSON\n", 1)[1])
    assert prompt_data["source_text"] == empty["source_text"]
    assert (
        drafts.get_draft(db, empty["import_id"])["document"]["workouts"][0]["steps"][1][
            "repeat"
        ]["finish"]
        == "current_cycle"
    )
    assert library.list_programs(db) == []


@pytest.mark.parametrize("malformed", [False, True])
def test_deepseek_wire_keeps_root_definitions_and_malformed_arguments_fail(
    tmp_path, malformed
):
    from types import SimpleNamespace
    from models.ai_providers import DeepSeekProvider

    db = Database(str(tmp_path / "wire.sqlite"))
    empty = capture(db)
    tools = adapter(db, empty)
    provider = DeepSeekProvider(api_key="test-key")
    recorded = {}

    def create(**kwargs):
        recorded.update(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                id="call1",
                                function=SimpleNamespace(
                                    name="parse_swim_import",
                                    arguments=(
                                        '{"content":'
                                        if malformed
                                        else json.dumps({"content": content()})
                                    ),
                                ),
                            )
                        ],
                    )
                )
            ]
        )

    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    result = provider.generate_with_tools(
        [{"role": "user", "content": "Interpret"}],
        tools.get_tool_schemas(),
        system_prompt=tools.system_prompt(),
    )
    actual_schema = next(
        t["function"]["parameters"]
        for t in recorded["tools"]
        if t["function"]["name"] == "parse_swim_import"
    )
    assert actual_schema == next(
        s["parameters"]
        for s in tools.get_tool_schemas()
        if s["name"] == "parse_swim_import"
    )
    assert (
        "$defs" in actual_schema
        and actual_schema["properties"]["content"]["$ref"] == "#/$defs/InitialContent"
    )
    call = result["tool_calls"][0]
    envelope = tools.execute_tool(call["name"], **call["arguments"])
    assert envelope["success"] is not malformed
    assert drafts.get_draft(db, empty["import_id"])["revision"] == (
        0 if malformed else 1
    )
    assert library.list_programs(db) == []


def test_reads_and_questions_are_bounded(tmp_path):
    db = Database(str(tmp_path / "limits.sqlite"))
    tools = adapter(db, capture(db))
    for _ in range(3):
        assert tools.execute_tool(
            "ask_swim_import_question", question="Which variant?"
        )["success"]
    assert not tools.execute_tool("ask_swim_import_question", question="Another?")[
        "success"
    ]
    for _ in range(4):
        assert tools.execute_tool("search_swim_exercises", query="synthetic")["success"]
    assert tools.execute_tool("get_swim_import")["error"] == "swim_coach_read_limit"


@pytest.mark.parametrize(
    "question",
    [
        "Программа сохранена. Продолжаем?",
        "Я сохранил тренировку. Что дальше?",
        "Тренировка отправлена в Garmin. Продолжить?",
        "Workout SAVED and SENT. Continue?",
        "Uploaded to the watch. Anything else?",
    ],
)
def test_model_completion_claims_are_not_accepted_as_questions(tmp_path, question):
    db = Database(str(tmp_path / "claims.sqlite"))
    tools = adapter(db, capture(db))
    result = tools.execute_tool("ask_swim_import_question", question=question)
    assert not result["success"] and result["error"] == "swim_coach_unverified_claim"
    assert tools.questions == []


@pytest.mark.parametrize(
    "question",
    [
        "Сколько отдыхать?",
        "Какой вариант упражнения выбрать?",
        "Нужно сохранить этот диапазон?",
        "Which side first?",
    ],
)
def test_clarification_questions_remain_available(tmp_path, question):
    db = Database(str(tmp_path / "questions.sqlite"))
    tools = adapter(db, capture(db))
    assert tools.execute_tool("ask_swim_import_question", question=question)["success"]
    assert tools.questions == [question]


@pytest.mark.parametrize("already_copied", [False, True])
def test_linked_source_cues_survive_coach_parse_preview_and_reopen(tmp_path, already_copied):
    from datetime import date

    from models.garmin_swim_delivery import project_garmin_swim
    from models.swim_delivery import SwimDeliveryUnsupported
    from models.swim_import import CaptureSource, PrepareDraft
    from models.swim_program_documents import validate_program_document
    from tests.smoke._swim_import_fixtures import CUE_SOURCE, EFFORT_CUE, PACE_CUE, coach_cue_content

    db = Database(str(tmp_path / "cues.sqlite"))
    empty = drafts.capture(db, CaptureSource(request_id=uuid4(), source_text=CUE_SOURCE))
    raw = coach_cue_content()
    series = raw["workouts"][0]["steps"][0]
    if already_copied:
        series["instructions"] = EFFORT_CUE
        series["steps"][1]["instructions"] = PACE_CUE
    tools = adapter(db, empty)
    result = tools.execute_tool("parse_swim_import", content=raw)
    assert result["success"]
    assert tools.execute_tool("parse_swim_import", content=raw) == result
    current = drafts.get_draft(db, empty["import_id"])
    observed = current["document"]["workouts"][0]["steps"][0]
    assert observed["instructions"].rstrip(".") == EFFORT_CUE
    assert observed["steps"][1]["instructions"].rstrip(".") == PACE_CUE
    assert observed["steps"][0]["instructions"] == ""
    assert observed["effort"] is None and observed["steps"][1]["effort"] is None
    assert observed["steps"][-1]["seconds"] == {"minimum": 20, "maximum": 20}
    assert observed["last_rest"] == "omit"
    assert current["summary"]["distance_meters"] == 450
    assert current["summary"]["source_gaps"] == []
    assert current["document"]["source_text"] == CUE_SOURCE

    preview = drafts.prepare(db, empty["import_id"], PrepareDraft(
        draft_revision=current["revision"], base_library_revision=0, request_id=uuid4(),
    ))
    assert preview["document"] == current["document"]
    saved = library.confirm_preview(db, preview["preview_id"])
    assert library.get_version(db, saved["program_id"], revision=1)["document"] == current["document"]
    with pytest.raises(SwimDeliveryUnsupported) as error:
        project_garmin_swim(validate_program_document(saved["document"]), "workout", date(2026, 12, 12))
    assert error.value.code == "garmin_unsupported_group_cue"


def test_overlapping_sibling_cue_spans_require_scope_without_saving(tmp_path):
    from models.swim_import import CaptureSource
    from tests.smoke._swim_import_fixtures import CUE_SOURCE, coach_cue_content

    db = Database(str(tmp_path / "ambiguous-cues.sqlite"))
    empty = drafts.capture(db, CaptureSource(request_id=uuid4(), source_text=CUE_SOURCE))
    raw = coach_cue_content()
    first, second, _rest = raw["workouts"][0]["steps"][0]["steps"]
    first["source_spans"] = [{**second["source_spans"][0], "start": 0}]
    tools = adapter(db, empty)
    result = tools.execute_tool("parse_swim_import", content=raw)
    assert result == {"success": False, "error": "swim_import_cue_scope_unclear"}
    assert drafts.get_draft(db, empty["import_id"]) == empty
    assert library.list_programs(db) == []


def test_inline_pace_cue_keeps_its_condition_on_the_second_part(tmp_path):
    from models.swim_import import CaptureSource

    source = "6×(50 м кроль + 25 м при усталости не быстрее 1:55 / 100 м; отдых 20 с)"
    inline = "25 м при усталости не быстрее 1:55 / 100 м"
    from tests.smoke._swim_import_fixtures import coach_cue_content

    db = Database(str(tmp_path / "inline-cue.sqlite"))
    empty = drafts.capture(db, CaptureSource(request_id=uuid4(), source_text=source))
    raw = coach_cue_content()
    raw["source_spans"] = [{"start": 0, "end": len(source)}]
    series = raw["workouts"][0]["steps"][0]
    series["source_spans"] = raw["source_spans"]
    for node, fragment in zip(series["steps"], ("50 м кроль", inline, "отдых 20 с"), strict=True):
        start = source.index(fragment)
        node["source_spans"] = [{"start": start, "end": start + len(fragment)}]
    result = adapter(db, empty).execute_tool("parse_swim_import", content=raw)
    assert result["success"]
    observed = drafts.get_draft(db, empty["import_id"])["document"]["workouts"][0]["steps"][0]
    assert observed["instructions"] == ""
    assert observed["steps"][0]["instructions"] == ""
    assert observed["steps"][1]["instructions"] == inline


@pytest.mark.parametrize("already_copied", [False, True])
def test_parenthesis_does_not_promote_a_leg_pace_to_the_whole_series(tmp_path, already_copied):
    from models.swim_import import CaptureSource
    from tests.smoke._swim_import_fixtures import coach_cue_content

    coach_text = "темп 1:55 / 100 м"
    leg = f"25 м {coach_text}"
    source = f"6×(50 м кроль + {leg})."
    db = Database(str(tmp_path / "closing-parenthesis.sqlite"))
    empty = drafts.capture(db, CaptureSource(request_id=uuid4(), source_text=source))
    raw = coach_cue_content()
    raw["source_spans"] = [{"start": 0, "end": len(source)}]
    series = raw["workouts"][0]["steps"][0]
    series["source_spans"] = raw["source_spans"]
    series["last_rest"] = "unspecified"
    series["steps"].pop()
    for node, fragment in zip(series["steps"], ("50 м кроль", leg), strict=True):
        start = source.index(fragment)
        node["source_spans"] = [{"start": start, "end": start + len(fragment)}]
    if already_copied:
        series["steps"][1]["instructions"] = coach_text
    result = adapter(db, empty).execute_tool("parse_swim_import", content=raw)
    assert result["success"]
    observed = drafts.get_draft(db, empty["import_id"])["document"]["workouts"][0]["steps"][0]
    assert observed["instructions"] == ""
    assert observed["steps"][0]["instructions"] == ""
    assert observed["steps"][1]["instructions"] == (coach_text if already_copied else leg)


@pytest.mark.parametrize("already_copied", [False, True])
def test_attempts_step_can_own_a_cue_about_its_repeats(tmp_path, already_copied):
    from models.swim_import import CaptureSource
    from tests.smoke._swim_import_fixtures import coach_cue_content

    cue = "Каждый третий повтор сильнее"
    source = f"10–15 попыток скольжения, ориентир 10 м. {cue}."
    db = Database(str(tmp_path / "attempt-cue.sqlite"))
    empty = drafts.capture(db, CaptureSource(request_id=uuid4(), source_text=source))
    raw = coach_cue_content()
    raw["source_spans"] = [{"start": 0, "end": len(source)}]
    quantity = {
        "kind": "attempts", "count": {"minimum": 10, "maximum": 15}, "distance_hint_meters": 10,
    }
    raw["workouts"][0]["steps"] = [{
        "id": "gliding", "kind": "swim", "name": "Скольжение", "quantity": quantity,
        "source_spans": raw["source_spans"], "instructions": cue if already_copied else "",
    }]
    result = adapter(db, empty).execute_tool("parse_swim_import", content=raw)
    assert result["success"]
    draft = drafts.get_draft(db, empty["import_id"])
    observed = draft["document"]["workouts"][0]["steps"][0]
    assert observed["instructions"].rstrip(".") == cue
    assert observed["quantity"] == quantity and observed["effort"] is None
    assert draft["summary"]["distance_meters"] is None


def test_question_only_parse_call_is_treated_as_ask_question(tmp_path):
    db = Database(str(tmp_path / "question-shaped-parse.sqlite"))
    empty = capture(db)
    tools = adapter(db, empty)
    result = tools.execute_tool("parse_swim_import", question="Какая длина дорожки?")
    assert result["success"]
    assert tools.questions == ["Какая длина дорожки?"]
    assert tools.calls[-1]["tool_name"] == "ask_swim_import_question"
    assert drafts.get_draft(db, empty["import_id"]) == empty


def test_round_scope_question_names_workout_block_and_line(tmp_path):
    from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

    db = Database(str(tmp_path / "round-question.sqlite"))
    tools = adapter(db, capture(db, SERIES_WEEK))
    result = tools.execute_tool("parse_swim_import", content=flat_series_week())
    assert result["error"] == "swim_import_round_scope_unclear"
    assert tools.round_question == (
        "В ДЗ 1, блок «4 круга», строка «100 м купание»: "
        "плыть в каждом круге или один раз после всех кругов?"
    )
