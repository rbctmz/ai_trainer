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
PARSE_CLARIFICATIONS = {
    SWIM_COACH_CONTEXT_REQUIRED: (
        "Где проходит тренировка: бассейн или открытая вода? Для бассейна укажите "
        "длину дорожки в метрах. Ответьте в поле «Запрос Коучу»."
    ),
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
_RECOVERABLE_REASONS = frozenset({"truncated", "invalid_json"})
PARSE_FAILURE_CODES = {
    "truncated": "swim_coach_parse_truncated",
    "invalid_json": "swim_coach_parse_invalid_json",
    "empty_arguments": "swim_coach_parse_empty_arguments",
    "schema_error": "swim_coach_parse_schema_error",
}
RECOVERY_MESSAGE = (
    "Предыдущий вызов инструмента программы не был принят: его аргументы "
    "оказались повреждены или оборвались, черновик не изменён. Повтори вызов "
    "с полными, корректными аргументами по исходнику и диалогу, не сокращая "
    "содержание: все тренировки, серии и виды отдыха должны быть на месте."
)
RECOVERY_NOTE = (
    "Предыдущий вызов инструмента программы не был принят из-за повреждённых "
    "аргументов; черновик не изменён."
)


def _swim_output_token_cap() -> int:
    """Swim-turn output ceiling: swim setting, never below the global cap."""
    try:
        return max(
            int(Settings.AI_RESPONSE_MAX_TOKENS),
            int(Settings.SWIM_COACH_RESPONSE_MAX_TOKENS),
        )
    except (AttributeError, TypeError, ValueError):
        return 4096


def _parse_failure_reason(results: list) -> str | None:
    """Classify the first failed parse/patch entry without raw arguments.

    ``truncated`` requires both broken arguments and an explicit
    length-family finish reason (or a length finish with no arguments at
    all); everything else is reported without claiming a limit was hit.
    """
    for result in results or []:
        if result.get("success") or result.get("tool_name") not in PARSE_MUTATION_TOOLS:
            continue
        params = result.get("params") or {}
        if result.get("arguments_error") in _BROKEN_ARGUMENT_ERRORS:
            if result.get("finish_reason") in _TRUNCATED_FINISH_REASONS:
                return "truncated"
            return "invalid_json"
        if not params:
            if result.get("finish_reason") in _TRUNCATED_FINISH_REASONS:
                return "truncated"
            return "empty_arguments"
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
    try:
        manager = chat_manager_factory()
        chat_id = request.chat_id or manager.create_new_chat("Программа тренера")
        if manager.load_chat(chat_id) is None:
            raise SwimCoachTurnError("swim_coach_chat_not_found", 404, request)
        history = manager.get_chat_messages(chat_id)
        if not manager.add_message(chat_id, "user", request.message):
            raise OSError("chat write unavailable")
    except SwimCoachTurnError:
        raise
    except Exception as exc:
        raise SwimCoachTurnError(
            "swim_coach_history_unavailable", 503, request
        ) from exc
    return _stream_turn(db, request, tools, provider, manager, chat_id, history)


def _stream_turn(
    db: Any,
    request: SwimCoachTurnRequest,
    tools: SwimCoachTools,
    provider: Any,
    manager: Any,
    chat_id: str,
    history: list,
) -> Iterator[dict[str, Any]]:
    yield _event(type="meta", chat_id=chat_id, import_id=request.import_id)
    code = None
    results = []
    clarification = None
    required_tools = (
        INITIAL_PARSE_TOOLS
        if request.intent == "parse" and getattr(provider, "supports_required_tool_choice", False) is True
        else None
    )
    token_cap = _swim_output_token_cap()

    def run_attempt(user_input, history_messages, required):
        # Free-form model text is deliberately not a completion/status receipt.
        return run_native_tool_loop(
            provider,
            tools,
            user_input,
            history_messages,
            lambda _name, data: canonical_json(data),
            max_rounds=1 if required is not None else 2,
            required_first_tool_names=required,
            system_prompt_override=tools.system_prompt(),
            raise_provider_errors=True,
            max_tokens_override=token_cap,
        )

    # Assessment always uses the latest attempt; `results` keeps every
    # attempt chronologically for the tool-call events below.
    attempt_results: list = []
    attempt_call_start = 0
    in_recovery = False
    try:
        _untrusted_text, first_results = run_attempt(
            request.message, history, required_tools
        )
        results = list(first_results)
        attempt_results = first_results
        if (
            _parse_failure_reason(first_results) in _RECOVERABLE_REASONS
            and not tools.mutated
        ):
            # Issue #890: exactly one recovery attempt, and only after a
            # readback proves the draft revision is still the expected one —
            # a destroyed-arguments call wrote nothing, and a moved revision
            # means someone else wrote in the meantime.
            try:
                unchanged = (
                    drafts.get_draft(db, str(request.import_id))["revision"]
                    == request.expected_revision
                )
            except Exception:
                unchanged = False
            if unchanged:
                in_recovery = True
                attempt_call_start = len(tools.calls)
                recovery_required = (
                    (
                        INITIAL_PARSE_TOOLS
                        if tools.initial["document"] is None
                        else EXISTING_DRAFT_RECOVERY_TOOLS
                    )
                    if getattr(provider, "supports_required_tool_choice", False) is True
                    else None
                )
                _untrusted_text, retry_results = run_attempt(
                    RECOVERY_MESSAGE,
                    [
                        *history,
                        {"role": "user", "content": request.message},
                        {"role": "assistant", "content": RECOVERY_NOTE},
                    ],
                    recovery_required,
                )
                results.extend(retry_results)
                attempt_results = retry_results
        failed_count = sum(not result["success"] for result in attempt_results)
        attempt_calls = tools.calls[attempt_call_start:]
        rejected = [call["code"] for call in attempt_calls if not call["success"]]
        if not tools.mutated and failed_count == len(rejected) and len(set(rejected)) == 1:
            clarification = PARSE_CLARIFICATIONS.get(rejected[0])
        if failed_count and clarification is None:
            if any(
                call["code"] == "swim_coach_unverified_claim"
                for call in attempt_calls
            ):
                code = "swim_coach_unverified_claim"
            else:
                # Specific parse texts say the draft is unchanged, so they
                # apply only when this turn wrote nothing; after a mutation
                # the generic code plus the "already updated" suffix is the
                # truthful combination.
                reason = None if tools.mutated else _parse_failure_reason(attempt_results)
                code = (
                    PARSE_FAILURE_CODES[reason]
                    if reason is not None
                    else "swim_coach_tool_failed"
                )
    except NativeToolProviderError as exc:
        if in_recovery:
            results.extend(exc.tool_results or [])
        else:
            results = list(exc.tool_results or [])
        code = (
            "swim_coach_provider_payment_required"
            if exc.code == "payment_required"
            else "swim_coach_provider_failed"
        )
    except Exception:
        # A previous successful write may already be committed: always read back.
        code = "swim_coach_provider_failed"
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
        if not manager.add_message(chat_id, "assistant", text):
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
