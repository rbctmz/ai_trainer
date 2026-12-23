"""Import-only Coach turns: source first, bounded native tools, server status."""

from typing import Any, Callable, Iterator

from api.swim_coach_contract import SWIM_COACH_EVENT, SwimCoachTurnRequest
from config.settings import Settings
from data import swim_import_store as drafts
from models.ai_coach_runtime import NativeToolProviderError, run_native_tool_loop
from models.swim_coach_tools import (
    SWIM_COACH_CONTEXT_REQUIRED,
    SwimCoachTools,
    TOOL_SPECS,
    draft_questions,
    contains_completion_claim,
)
from models.swim_program import canonical_json
from models.swim_clarifications import SwimClarifications
from models.swim_import_series import alternation_hints
from models.swim_exercise_context import EXERCISE_GUIDANCE

LABELS = {
    "get_swim_import": "Просмотр программы",
    "search_swim_exercises": "Поиск упражнения",
    "get_swim_exercise": "Просмотр варианта упражнения",
    "get_swim_program": "Просмотр библиотеки",
    "parse_swim_import": "Разбор программы тренера",
    "patch_swim_import": "Правка черновика",
    "ask_swim_import_question": "Уточнение задания",
    "unsupported": "Недоступное действие",
}

INITIAL_PARSE_TOOLS = frozenset({"parse_swim_import", "ask_swim_import_question"})
# Recovery on an already-parsed draft must offer the patch tool, not a
# re-parse the store would reject as already parsed (Codex review round 1).
EXISTING_DRAFT_RECOVERY_TOOLS = frozenset(
    {"patch_swim_import", "ask_swim_import_question"}
)
_SERIES_MISMATCH = "swim_import_series_mismatch"
_SERIES_STOP = (
    "Коуч не смог восстановить серии по исходнику. Исходник сохранён. "
    "Черновик не изменён. Проверьте программу и исправьте структуру вручную."
)
PARSE_CLARIFICATIONS = {
    SWIM_COACH_CONTEXT_REQUIRED: (
        "Где проходит тренировка: бассейн или открытая вода? Для бассейна укажите "
        "длину дорожки в метрах. Ответьте в поле «Запрос Коучу»."
    ),
    _SERIES_MISMATCH: _SERIES_STOP,
    "swim_import_cue_scope_unclear": (
        "К какой серии или отрезку относится указание тренера по темпу или усилию? "
        "Уточните в поле «Запрос Коучу» или внесите указание в структуру вручную."
    ),
}

PROVIDER_ERRORS = {
    "swim_coach_provider_payment_required": "На балансе провайдера ИИ недостаточно средств.",
    "swim_coach_provider_failed": "Провайдер ИИ не смог обработать запрос.",
    # Issue #890: four distinguishable parse failures. The truncated text may
    # claim an exhausted limit only because the classifier requires an
    # explicit length-family finish reason from the provider.
    "swim_coach_parse_truncated": (
        "Ответ Коуча оборвался на формировании структуры программы: "
        "подтверждённо исчерпан лимит длины ответа модели, черновик не изменён."
    ),
    "swim_coach_parse_invalid_json": (
        "Коуч вернул структуру программы в повреждённом формате, "
        "черновик не изменён."
    ),
    "swim_coach_parse_empty_arguments": (
        "Коуч не вернул структуру программы, черновик не изменён."
    ),
    "swim_coach_parse_schema_error": (
        "Коуч вернул структуру программы, которая не прошла проверку, "
        "черновик не изменён."
    ),
}

PARSE_MUTATION_TOOLS = frozenset({"parse_swim_import", "patch_swim_import"})
_BROKEN_ARGUMENT_ERRORS = frozenset({"invalid_json", "non_object_arguments"})
# Only explicit length tokens count as confirmed exhaustion; a bare
# Responses `incomplete` without a max-output-tokens reason does not
# (Codex review round 1, PR #891).
_TRUNCATED_FINISH_REASONS = frozenset({"length", "max_tokens"})
_REPEAT_STOP = (
    "Ответ уже получен. Коуч повторил вопрос, поэтому разбор остановлен. "
    "Черновик не изменён. Продолжите разбор вручную или уточните другое задание."
)
_TURN_STOPS = frozenset({_SERIES_STOP, _REPEAT_STOP})
PARSE_FAILURE_CODES = {
    "truncated": "swim_coach_parse_truncated",
    "invalid_json": "swim_coach_parse_invalid_json",
    "empty_arguments": "swim_coach_parse_empty_arguments",
    "schema_error": "swim_coach_parse_schema_error",
}
RECOVERY_MESSAGE = (
    "Предыдущий ответ был повреждён или оборвался, черновик не изменён. "
    "Вызови инструмент программы ещё раз "
    "с полными, корректными аргументами по исходнику и диалогу, не сокращая "
    "содержание: все тренировки, серии и виды отдыха должны быть на месте."
)
_RECOVERY_MESSAGES = {
    "truncated": RECOVERY_MESSAGE,
    "invalid_json": RECOVERY_MESSAGE,
    "answered": "Продолжи разбор с учётом полученного ответа. Задавай только новые вопросы.",
    _SERIES_MISMATCH: "Повтори разбор всей недели по исходнику и ответам, по одному шагу на строку с дистанцией.",
}
RECOVERY_NOTE = "Предыдущий ответ не был принят. Черновик не изменён."


def _swim_output_token_cap() -> int:
    """Swim-turn output ceiling: swim setting, never below the global cap."""
    try:
        return max(
            int(Settings.AI_RESPONSE_MAX_TOKENS),
            int(Settings.SWIM_COACH_RESPONSE_MAX_TOKENS),
        )
    except (AttributeError, TypeError, ValueError):
        return 4096


def _parse_round_failure(
    calls: list[dict[str, Any]], finish_reason: str | None, *, expecting_parse: bool,
) -> str | None:
    """Reject the entire response before a valid prefix can write a partial draft."""
    mutations = [call for call in calls if call.get("name") in PARSE_MUTATION_TOOLS]
    if finish_reason in _TRUNCATED_FINISH_REASONS and (
        mutations or (not calls and expecting_parse)
    ):
        return "truncated"
    if mutations and any(call.get("arguments_error") in _BROKEN_ARGUMENT_ERRORS for call in calls):
        return "invalid_json"
    if any(not call.get("arguments") for call in mutations):
        return "empty_arguments"
    # Enforce the one-mutation limit before the first write. Identical
    # requests with different provider call IDs remain idempotent.
    if len(mutations) > 1:
        commands = {(call["name"], canonical_json(call["arguments"])) for call in mutations}
        if len(commands) > 1:
            return "schema_error"
    return None


class SwimCoachTurnError(ValueError):
    def __init__(self, code: str, status: int, request: SwimCoachTurnRequest):
        self.code, self.status = code, status
        self.detail = {
            "code": code,
            "import_id": str(request.import_id),
            "revision": request.expected_revision,
        }
        super().__init__(code)


def _event(**value: Any) -> dict[str, Any]:
    return SWIM_COACH_EVENT.validate_python(value).model_dump(mode="json")


def _native_provider(request: SwimCoachTurnRequest, provider_resolver: Callable) -> Any:
    try:
        provider = provider_resolver(request.provider)
        if provider is None:
            raise SwimCoachTurnError("swim_coach_provider_unavailable", 503, request)
        available = getattr(provider, "is_available", None)
        if callable(available) and not available():
            raise SwimCoachTurnError("swim_coach_provider_unavailable", 503, request)
        supports = getattr(provider, "supports_native_tools", None)
        if (
            not callable(supports)
            or not supports()
            or not callable(getattr(provider, "generate_with_tools", None))
        ):
            raise SwimCoachTurnError("swim_coach_native_required", 422, request)
    except SwimCoachTurnError:
        raise
    except Exception as exc:
        raise SwimCoachTurnError(
            "swim_coach_provider_unavailable", 503, request
        ) from exc
    return provider


def _clarifications(
    tools: SwimCoachTools, message: str, previous: Any, *, chat_id: str | None = None,
) -> SwimClarifications:
    # Reparse history is already scoped by chat_id in the verified SQL receipt.
    initial = tools.initial
    binding = drafts._hash([
        str(tools.db.db_path), tools.import_id, tools.expected_revision, initial["source_sha256"], chat_id,
    ])
    source = initial["source_text"] if initial["document"] is None else ""
    memory = SwimClarifications(source, binding, previous, message)
    tools.series_answer = {**memory.rounds.choices, **memory.rests}
    return memory


def prepare_turn(
    db: Any,
    request: SwimCoachTurnRequest,
    *,
    provider_resolver: Callable,
    chat_manager_factory: Callable,
) -> Iterator[dict[str, Any]]:
    """Preflight synchronously before creating a stream or touching a provider."""
    try:
        tools = SwimCoachTools(
            db,
            import_id=str(request.import_id),
            expected_revision=request.expected_revision,
            request_id=str(request.request_id),
        )
    except drafts.SwimImportError as exc:
        raise SwimCoachTurnError(exc.code, exc.status, request) from exc
    if request.intent == "parse" and tools.initial["document"] is not None:
        raise SwimCoachTurnError("swim_coach_already_parsed", 409, request)
    provider = _native_provider(request, provider_resolver)
    try:
        manager = chat_manager_factory()
        chat_id = request.chat_id or manager.create_new_chat("Программа тренера")
        chat = manager.load_chat(chat_id)
        if chat is None:
            raise SwimCoachTurnError("swim_coach_chat_not_found", 404, request)
        history = chat.get("messages", [])
        previous = chat.get("swim_rounds") if history and history[-1].get("role") == "assistant" else None
        memory = _clarifications(tools, request.message, previous, chat_id=chat_id)
        if not manager.add_message(chat_id, "user", request.message):
            raise OSError("chat write unavailable")
    except SwimCoachTurnError:
        raise
    except Exception as exc:
        raise SwimCoachTurnError(
            "swim_coach_history_unavailable", 503, request
        ) from exc
    return _stream_turn(db, request, tools, provider, manager, chat_id, history, memory)


def _run_tools(
    db: Any,
    request: SwimCoachTurnRequest,
    tools: SwimCoachTools,
    provider: Any,
    history: list,
    memory: SwimClarifications,
) -> tuple[list[dict[str, Any]], str | None, str | None]:
    """Share two native rounds across parsing and all recovery paths."""
    reminder = memory.rounds.reminder()
    if tools.initial["document"] is None:
        history = memory.history(history)
        reminder += alternation_hints(tools.initial["source_text"])
        reminder += (
            "Если остались существенные неясности, вызови ask_swim_import_question один раз "
            "с коротким списком до 500 символов. Пронумеруй вопросы по образцу «1) …? 2) …?», попроси "
            "ответить по номерам. Не угадывай пропущенные данные.\n"
        )
        # Provider-only data, shared by both attempts but never stored in chat.
        if hints := tools.exercise_hints():
            reminder += EXERCISE_GUIDANCE
            history = [{"role": "user", "content": hints}, *history]
    code = None
    results = []
    clarification = None
    required_tools = (
        INITIAL_PARSE_TOOLS
        if request.intent == "parse" and getattr(provider, "supports_required_tool_choice", False) is True
        else None
    )
    token_cap = _swim_output_token_cap()
    rounds_left = 2
    round_failure = None
    recovery = None

    def already_answered(call: dict[str, Any]) -> bool:
        args = call.get("arguments")
        return (
            call.get("name") in INITIAL_PARSE_TOOLS
            and isinstance(args, dict) and set(args) == {"question"}
            and isinstance(args["question"], str) and len(args["question"]) <= 500
            and not contains_completion_claim(args["question"])
            and memory.answered(args["question"])
        )

    def accept_round(calls: list[dict[str, Any]], finish_reason: str | None) -> bool:
        nonlocal rounds_left, round_failure
        rounds_left -= 1
        round_failure = _parse_round_failure(
            calls, finish_reason,
            expecting_parse=(
                not tools.mutated and not tools.questions
                and (tools.initial["document"] is None or recovery is not None)
            ),
        )
        if not round_failure and calls and not tools.mutated and all(map(already_answered, calls)):
            round_failure = "answered"
        return round_failure is None

    def run_attempt(user_input, history_messages, required):
        # Free-form model text is deliberately not a completion/status receipt.
        return run_native_tool_loop(
            provider,
            tools,
            user_input,
            history_messages,
            lambda _name, data: canonical_json(data),
            max_rounds=1 if tools.propose_only or required is not None else rounds_left,
            accept_round=accept_round,
            stop_on_tool_error=True,
            required_first_tool_names=required,
            system_prompt_override=reminder + tools.system_prompt(flat_series=recovery == _SERIES_MISMATCH),
            raise_provider_errors=True,
            max_tokens_override=token_cap,
        )

    # Assessment always uses the latest attempt; `results` keeps every
    # attempt chronologically for the tool-call events below.
    try:
        _untrusted_text, attempt_results = run_attempt(request.message, history, required_tools)
        results.extend(attempt_results)
        attempt_start = 0
        recoverable = round_failure
        # A series mismatch is reported by the executor, unlike malformed
        # arguments. Count runtime results too: unavailable tools may bypass the adapter.
        if (
            tools.initial["document"] is None and len(attempt_results) == len(tools.calls) == 1
            and tools.calls[0]["tool_name"] == "parse_swim_import"
            and not tools.calls[0]["success"] and tools.calls[0]["code"] == _SERIES_MISMATCH
        ):
            recoverable = _SERIES_MISMATCH
        if rounds_left and recoverable in _RECOVERY_MESSAGES and not tools.mutated:
            # All recovery paths share one budget and one fresh revision check.
            try:
                unchanged = (
                    drafts.get_draft(db, str(request.import_id))["revision"]
                    == request.expected_revision
                )
            except Exception:
                unchanged = False
            if unchanged:
                recovery = recoverable
                attempt_start = len(tools.calls)
                recovery_required = (
                    (
                        INITIAL_PARSE_TOOLS
                        if tools.initial["document"] is None
                        else EXISTING_DRAFT_RECOVERY_TOOLS
                    )
                    if getattr(provider, "supports_required_tool_choice", False) is True
                    else None
                )
                note = "Ответ уже получен. Черновик не изменён." if recovery == "answered" else RECOVERY_NOTE
                _untrusted_text, attempt_results = run_attempt(
                    _RECOVERY_MESSAGES[recovery],
                    [
                        *history,
                        {"role": "user", "content": request.message},
                        {"role": "assistant", "content": note},
                    ],
                    recovery_required,
                )
                results.extend(attempt_results)
        tools.questions = [q for q in tools.questions if not memory.answered(q)]
        if round_failure == "answered" or (recovery == "answered" and not attempt_results and not round_failure):
            return results, None if tools.questions else _REPEAT_STOP, None
        failed = [result for result in attempt_results if not result["success"]]
        if (
            recovery == _SERIES_MISMATCH and not tools.mutated and not tools.questions
            and not failed and not round_failure
        ):
            return results, _SERIES_STOP, None
        rejected = [call["code"] for call in tools.calls[attempt_start:] if not call["success"]]
        if not tools.mutated and len(failed) == len(rejected) and len(set(rejected)) == 1:
            clarification = (
                tools.round_question if rejected[0] == "swim_import_round_scope_unclear"
                else PARSE_CLARIFICATIONS.get(rejected[0])
            )
        if (failed or round_failure) and clarification is None:
            if "swim_coach_unverified_claim" in rejected:
                code = "swim_coach_unverified_claim"
            elif tools.mutated:
                # Specific parse errors all say the draft is unchanged.
                code = "swim_coach_tool_failed"
            elif round_failure:
                code = PARSE_FAILURE_CODES[round_failure]
            elif any(result["tool_name"] in PARSE_MUTATION_TOOLS for result in failed):
                code = PARSE_FAILURE_CODES["schema_error"]
            else:
                code = "swim_coach_tool_failed"
    except NativeToolProviderError as exc:
        results.extend(exc.tool_results or [])
        code = (
            "swim_coach_provider_payment_required"
            if exc.code == "payment_required"
            else "swim_coach_provider_failed"
        )
    except Exception:
        # A previous successful write may already be committed: always read back.
        code = "swim_coach_provider_failed"
    return results, clarification, code


def _stream_turn(
    db: Any,
    request: SwimCoachTurnRequest,
    tools: SwimCoachTools,
    provider: Any,
    manager: Any,
    chat_id: str,
    history: list,
    memory: SwimClarifications,
) -> Iterator[dict[str, Any]]:
    yield _event(type="meta", chat_id=chat_id, import_id=request.import_id)
    results, clarification, code = _run_tools(db, request, tools, provider, history, memory)
    for result in results:
        name = (
            result["tool_name"] if result["tool_name"] in TOOL_SPECS else "unsupported"
        )
        yield _event(
            type="tool_call",
            name=LABELS[name],
            tool_name=name,
            status="done" if result["success"] else "error",
            native=True,
        )
    try:
        current = drafts.get_draft(db, str(request.import_id))
        revision = current["revision"]
        readback_status = "current"
        if revision != request.expected_revision + int(tools.mutated):
            code = "swim_import_stale"
        questions = list(
            dict.fromkeys([*tools.questions, *draft_questions(current["document"])])
        )[:10]
        if any(contains_completion_claim(q) for q in questions):
            code = code or "swim_coach_unverified_claim"
            questions = [q for q in questions if not contains_completion_claim(q)]
        status = "draft" if current["document"] is not None else "unparsed"
        if clarification and status == "unparsed" and code is None:
            questions = list(dict.fromkeys([clarification, *questions]))[:10]
    except drafts.SwimImportError as exc:
        revision = tools.last_confirmed_revision
        readback_status = "unavailable"
        questions, status, code = [], "error", exc.code
    # A provider failure changes the public turn status, not the verified
    # source or the user's choices. Preserve only this turn's updated state.
    provider_failed = code in {"swim_coach_provider_failed", "swim_coach_provider_payment_required"}
    keep_memory = (
        status == "unparsed" and revision == request.expected_revision and not tools.mutated
        and (code is None or provider_failed)
    )
    if code is not None:
        status = "error"
        if text := PROVIDER_ERRORS.get(code):
            text += (
                " Черновик уже обновился. Проверьте изменения перед повтором."
                if tools.mutated
                else " Исходник сохранён."
            )
            if code in PARSE_FAILURE_CODES.values() and not tools.mutated:
                # Issue #890: name the concrete continuation from the same
                # retained source instead of sending the user to an
                # unchanged draft.
                text += (
                    " Нажмите «Разобрать с Коучем», чтобы продолжить из того же исходника."
                    if request.intent == "parse"
                    else " Напишите Коучу ещё раз в диалоге, чтобы продолжить из того же исходника."
                )
        else:
            text = "Не удалось завершить ответ Коуча. Откройте актуальный черновик и проверьте результат."
            if tools.mutated:
                text += " Черновик уже обновился. Проверьте изменения перед повтором."
    elif tools.mutated:
        text = "Черновик обновлён. Проверьте программу и подтвердите сохранение."
    elif len(questions) == 1 and questions[0] in _TURN_STOPS:
        text, questions = questions[0], []
    elif questions:
        text = "Нужно уточнить задание тренера."
    else:
        code = "swim_coach_no_change"
        text = (
            "Коуч ответил, но не запустил разбор. Исходник сохранён."
            if status == "unparsed"
            else "Коуч ответил. Черновик остался без изменений."
        )
    if questions:
        text += "\n\n" + "\n".join(f"• {question}" for question in questions)
    try:
        state = memory.snapshot(questions, keep_pending=provider_failed) if keep_memory else None
        kwargs = {"swim_rounds": state} if state else {}
        if not manager.add_message(chat_id, "assistant", text, **kwargs):
            raise OSError("chat write unavailable")
    except Exception:
        status, code = "error", "swim_coach_history_unavailable"
        text = "История диалога недоступна. Откройте актуальный черновик и проверьте результат."
    yield _event(
        type="swim_import",
        import_id=request.import_id,
        revision=revision,
        status=status,
        code=code,
        library_saved=False,
        readback_status=readback_status,
    )
    yield _event(type="token", content=text)
    yield _event(
        type="done",
        chat_id=chat_id,
        import_id=request.import_id,
        revision=revision,
        readback_status=readback_status,
    )


def propose_reparse(
    db: Any,
    request: SwimCoachTurnRequest,
    history: list[dict[str, str]],
    *,
    provider_resolver: Callable,
) -> dict[str, Any]:
    """Run a source-only turn. The tool adapter cannot write a draft in this mode."""
    tools = SwimCoachTools(
        db, import_id=str(request.import_id), expected_revision=request.expected_revision,
        request_id=str(request.request_id), propose_only=True,
    )
    previous = history[-1].pop("swim_rounds", None) if history else None
    memory = _clarifications(tools, request.message, previous)
    provider = _native_provider(request, provider_resolver)
    _, clarification, code = _run_tools(db, request, tools, provider, history, memory)
    if code:
        # A concurrent write may have invalidated the proposal during tool
        # validation. Report the actual state instead of a provider/schema error.
        current = drafts.get_draft(db, str(request.import_id))
        if current["revision"] != request.expected_revision:
            raise drafts.SwimImportError("stale")
        raise SwimCoachTurnError(code, 422, request)
    proposal = tools.proposal
    questions = [clarification] if clarification else []
    questions.extend(tools.questions)
    if proposal:
        questions.extend(draft_questions(proposal["document"]))
    if questions:
        result = {"message": "\n".join(questions[:10]), "document": None, "summary": None}
        result["swim_rounds"] = memory.snapshot([] if clarification in _TURN_STOPS else questions[:10])
        return result
    if not proposal:
        raise SwimCoachTurnError("swim_coach_no_change", 422, request)
    return {
        "message": "Новый разбор готов для сравнения. Текущий черновик не изменён.",
        "document": proposal["document"],
        "summary": proposal["summary"],
    }
