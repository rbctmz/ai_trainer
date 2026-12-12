"""Coach endpoints: streaming chat + history."""
from __future__ import annotations
from services.snapshot_runtime import backup_status

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator, Mapping, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from api.coach_service import resolve_provider, stream_tokens, supports_streaming
from api.deps import get_database
from api.operational_state import build_operational_state, latest_iso_from_database
from api.readiness_conflicts import build_readiness_conflict_report
from api.readiness_snapshot import build_readiness_snapshot
from api.recovery_replan_loop import run_recovery_replan_loop
from api.today_snapshot import (
    _day_session,
    day_parent_session_ids,
    _resolve_proposal,
    _resolve_state,
    build_coach_session_evidence,
    build_today_decision_story_from_sources,
)
from config.settings import Settings
from data.database import Database
from services.planning_cycles import current_plan_snapshot, actionable
from models.ai_coach_runtime import (
    apply_response_contract_to_final_response,
    build_grounding_tool_results,
    create_chat_synthesis_system_prompt,
    build_chat_synthesis_prompt,
    resolve_turn_tool_results,
    revalidate_with_correction,
    synthesize_ai_chat_response,
)
from models.coach_decisions import (
    NO_REVISIT_REQUIRED,
    CoachDecision,
    build_coach_decision,
    scope_for_proposal_actions,
)
from models.coach_narrative_evidence import (
    build_coach_narrative_evidence,
    fail_closed_coach_narrative,
    validate_coach_narrative,
)
from models.ai_tools import AITools
from models.chat_manager import ChatManager
from models.planning_checkpoints import restore_goal_plan_from_checkpoint
from models.coach_tool_presenter import format_tool_result
from services.agent_log import PROPOSAL_RESOLVED, record_agent_decision
from services.intervals_plan_delivery import athlete_local_date
from utils.product_semantics import tool_label
from api.routers.swim_coach import router as swim_coach_router

router = APIRouter(prefix="/api/coach", tags=["coach"])
router.include_router(swim_coach_router)


class ChatRequest(BaseModel):
    message: str
    chat_id: Optional[str] = None
    context_days: int = 30
    provider: Optional[str] = None


class ChatRenameRequest(BaseModel):
    title: str


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _load_coach_plan_boundary(db: Database) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Read one checkpoint and restore the plan from that exact boundary."""
    context, checkpoint = current_plan_snapshot(db)
    if not actionable(context):
        checkpoint = None
    plan = restore_goal_plan_from_checkpoint(checkpoint) if checkpoint else None
    return checkpoint, plan


def _resolve_coach_today_action(
    db: Database,
    *,
    checkpoint: Mapping[str, Any] | None,
    loop_result: Mapping[str, Any],
) -> dict[str, Any]:
    """Resolve Coach's story action through the canonical Today proposal gate."""
    proposal = _resolve_proposal(db, loop_result, checkpoint)
    _state, _reason, action = _resolve_state(
        checkpoint=checkpoint,
        report=loop_result.get("readiness_conflicts") or {},
        outcome=loop_result.get("outcome"),
        proposal=proposal,
        readiness_error=None,
    )
    return action


def _chat_manager() -> ChatManager:
    # Honors Settings.CHATS_DIR, so acceptance/demo isolation keeps working.
    return ChatManager()


@router.post("/chat")
def coach_chat(
    req: ChatRequest,
    db: Database = Depends(get_database),
    demo: bool = False,
) -> StreamingResponse:
    request_started_at = time.monotonic()
    message = (req.message or "").strip()
    if not message:
        raise HTTPException(status_code=422, detail="message is empty")

    provider = resolve_provider(req.provider)
    if provider is None:
        raise HTTPException(
            status_code=503,
            detail="No AI provider available. Set a key in .env (e.g. DEEPSEEK_API_KEY).",
        )

    chat_manager = _chat_manager()
    chat_id = req.chat_id or chat_manager.create_new_chat()
    decision_event_id = str(uuid.uuid4())
    observed_at_utc = datetime.now(timezone.utc)
    try:
        local_today = athlete_local_date(observed_at_utc)
    except Exception:
        local_today = None
    chat_manager.add_message(chat_id, "user", message)
    history = chat_manager.get_chat_messages(chat_id)[:-1]
    ai_tools = AITools(db)
    # Keep the same checkpoint boundary as the Today snapshot, which captures
    # the active plan before the recovery loop can create a new checkpoint.
    cycle_context, selected_checkpoint = current_plan_snapshot(db)
    today_checkpoint = selected_checkpoint if actionable(cycle_context) else None
    goal_plan = restore_goal_plan_from_checkpoint(today_checkpoint) if today_checkpoint else None
    latest_data_at = latest_iso_from_database(db)
    has_data = latest_data_at is not None
    readiness_snapshot = (
        build_readiness_snapshot(
            db,
            as_of=local_today,
            observed_at_utc=observed_at_utc,
            prefer_persisted_load=True,
        )
        if local_today is not None
        else {
            "score": None,
            "status": "unknown",
            "reason": "ATHLETE_TIMEZONE is invalid.",
            "missing_inputs": ["sleep", "hrv", "resting_hr"],
        }
    )
    if local_today is not None:
        try:
            session_evidence = build_coach_session_evidence(
                db,
                as_of=local_today,
            )
        except Exception:
            session_evidence = {"status": "unavailable", "rows": []}
    else:
        session_evidence = {"status": "unavailable", "rows": []}
    try:
        if local_today is None:
            raise ValueError("ATHLETE_TIMEZONE is invalid")
        recovery_replan = run_recovery_replan_loop(
            db,
            today=local_today,
            decision_event_id=decision_event_id,
        )
        readiness_conflicts = recovery_replan["readiness_conflicts"]
    except Exception as exc:
        # Audit persistence must never block a coach answer.
        readiness_conflicts = (
            build_readiness_conflict_report(db, today=local_today)
            if local_today is not None
            else {"data_gap": True, "reason": str(exc), "conflicts": []}
        )
        recovery_replan = {
            "outcome": "error",
            "decision": None,
            "proposal": None,
            "proposal_gap": str(exc),
            "readiness_conflicts": readiness_conflicts,
        }

    if local_today is not None:
        today_action = _resolve_coach_today_action(
            db,
            checkpoint=today_checkpoint,
            loop_result=recovery_replan,
        )
        today_session = _day_session(
            readiness_conflicts,
            goal_plan,
            local_today.isoformat(),
        )
        ai_tools.today_decision_story = build_today_decision_story_from_sources(
            db,
            as_of=local_today.isoformat(),
            session_id=(today_session or {}).get("session_id"),
            session_ids=day_parent_session_ids(goal_plan, local_today.isoformat()),
            readiness=readiness_snapshot,
            subjective_wellness=readiness_snapshot.get("subjective_wellness"),
            primary_action=today_action,
            rule_versions={
                "readiness": readiness_snapshot.get("rule_version"),
                "gate": readiness_conflicts.get("rule_version"),
            },
            expected_checkpoint_id=today_checkpoint.get("id")
            if today_checkpoint
            else None,
        )
        ai_tools.today_decision_context = {
            "cycle_context": cycle_context,
            "date": local_today.isoformat(),
            "checkpoint_id": today_checkpoint.get("id") if today_checkpoint else None,
            "readiness": readiness_snapshot,
            "story": ai_tools.today_decision_story,
        }

    load_metrics_context = _load_metrics_context(ai_tools)

    def stream() -> Iterator[str]:
        message_id = str(uuid.uuid4())[:8]
        # ASR-PERF-2 (Issue #241): time-to-first-token, observation not a
        # gate — provider latency isn't deterministic even across live runs.
        first_token_ms: Optional[float] = None
        yield _sse(
            {
                "type": "meta",
                "cycle_context": cycle_context,
                "chat_id": chat_id,
                "metrics_window_days": load_metrics_context.get("metrics_window_days"),
                "as_of_date": load_metrics_context.get("as_of_date"),
                "load_metrics": load_metrics_context,
                "readiness_snapshot": readiness_snapshot,
                "readiness_conflicts": readiness_conflicts,
                "recovery_replan": recovery_replan,
                "operational_state": build_operational_state(
                    db,
                    demo=demo,
                    has_data=has_data,
                    latest_data_at=latest_data_at,
                ),
            }
        )
        event_proposal_actions: list[str] = []
        recovery_proposal = recovery_replan.get("proposal")
        if isinstance(recovery_proposal, dict) and recovery_proposal.get("status") == "pending":
            event_proposal_actions.append("recovery_replan")
            yield _sse(
                {
                    "type": "proposal",
                    "proposal_id": recovery_proposal.get("id"),
                    "action": recovery_proposal.get("action"),
                    "status": recovery_proposal.get("status"),
                    "params": recovery_proposal.get("params") or {},
                    "preview": recovery_proposal.get("preview") or {},
                }
            )
        try:
            # Скрытый шаг выбора инструментов: нативный tools-цикл для
            # провайдеров с function calling, маркерный первый проход — для
            # остальных (Issue #190). Форма tool_results одинаковая.
            turn = resolve_turn_tool_results(
                provider=provider,
                ai_tools=ai_tools,
                user_input=message,
                history_messages=history,
                tool_result_formatter=format_tool_result,
                today=local_today,
            )
            _rendered_response = turn["rendered_response"]
            tool_results = turn["tool_results"]
            native_used = bool(turn["native"])
            grounding_used = False
            if not tool_results:
                # Ни одного вызова инструментов ни на одном из путей — без
                # данных сырой ответ уходит сфабрикованным (issue #188).
                # Собираем базовый набор реальных данных и синтезируем по ним.
                tool_results = build_grounding_tool_results(ai_tools, format_tool_result)
                grounding_used = bool(tool_results)

            for item in tool_results:
                yield _sse(
                    {
                        "type": "tool_call",
                        "name": tool_label(item["tool_name"]),
                        "tool_name": item["tool_name"],
                        "status": "done",
                        "auto": grounding_used,
                        "native": native_used and not grounding_used,
                    }
                )
                raw_result = item.get("raw_result") or {}
                if raw_result.get("is_proposal"):
                    event_proposal_actions.append(str(raw_result.get("action") or ""))
                    saved_proposal = db.save_coach_proposal(
                        action=raw_result.get("action"),
                        params=raw_result.get("params", {}),
                        preview=raw_result.get("preview", {}),
                        chat_id=chat_id,
                        message_id=message_id,
                        decision_event_id=decision_event_id,
                        source="coach_tool",
                    )
                    yield _sse(
                        {
                            "type": "proposal",
                            "proposal_id": saved_proposal.get("id"),
                            "action": saved_proposal.get("action"),
                            "status": saved_proposal.get("status"),
                            "params": saved_proposal.get("params", {}),
                            "preview": saved_proposal.get("preview", {}),
                        }
                    )

            if tool_results and supports_streaming(provider):
                synthesis_prompt = build_chat_synthesis_prompt(
                    history_messages=history,
                    user_input=message,
                    tool_results=tool_results,
                )
                synthesis_system_prompt = create_chat_synthesis_system_prompt(
                    goal_plan=goal_plan,
                    today=local_today,
                )
                streamed_final = ""
                for delta in stream_tokens(
                    provider,
                    synthesis_prompt,
                    system_prompt=synthesis_system_prompt,
                ):
                    streamed_final += delta

                final = (
                    apply_response_contract_to_final_response(streamed_final, None)
                    if streamed_final.strip()
                    else _rendered_response
                )
            else:
                # Инструменты уже выполнены выше — синтезируем напрямую,
                # не прогоняя их второй раз через finalize_ai_chat_response.
                if tool_results:
                    final = (
                        synthesize_ai_chat_response(
                            provider=provider,
                            history_messages=history,
                            user_input=message,
                            tool_results=tool_results,
                            goal_plan=goal_plan,
                            today=local_today,
                        )
                        or _rendered_response
                    )
                else:
                    final = _rendered_response
                final = apply_response_contract_to_final_response(final, None)

            if not str(final or "").strip():
                raise RuntimeError("AI-провайдер вернул пустой ответ. Повторите запрос.")

            evidence = None
            try:
                evidence = build_coach_narrative_evidence(
                    readiness_snapshot=readiness_snapshot,
                    tool_results=tool_results,
                    session_evidence=session_evidence,
                    goal_plan=goal_plan,
                    athlete_timezone=Settings.ATHLETE_TIMEZONE,
                    observed_at_utc=observed_at_utc,
                )
                gate_result = validate_coach_narrative(final, evidence)
            except Exception:
                gate_result = fail_closed_coach_narrative()
            if evidence is not None:
                # One bounded corrective retry: a single contradicted claim must
                # not throw away an otherwise useful briefing (#528 behavior).
                gate_result = revalidate_with_correction(
                    provider=provider,
                    gate_result=gate_result,
                    evidence=evidence,
                    history_messages=history,
                    user_input=message,
                    tool_results=tool_results,
                    goal_plan=goal_plan,
                    today=local_today,
                )
            final = gate_result.delivered_text
            for chunk in _chunk(final):
                if first_token_ms is None:
                    first_token_ms = (time.monotonic() - request_started_at) * 1000
                yield _sse({"type": "token", "content": chunk})

            _save_decision(
                db,
                final,
                chat_id=chat_id,
                message_id=message_id,
                decision_event_id=decision_event_id,
                load_metrics_context=load_metrics_context,
                evidence_gate=gate_result.metadata(),
                proposal_actions=tuple(event_proposal_actions),
            )
            chat_manager.add_message(chat_id, "assistant", final)

            yield _sse(
                {
                    "type": "done",
                    "backup": backup_status(db, demo=demo),
                    "message_id": message_id,
                    "chat_id": chat_id,
                    "first_token_ms": first_token_ms,
                    "evidence_gate": gate_result.metadata(),
                }
            )
        except Exception as exc:  # surface errors to the client instead of hanging
            error_message = str(exc)
            yield _sse(
                {
                    "type": "error",
                    "message": error_message,
                    "readiness_snapshot": readiness_snapshot,
                    "operational_state": build_operational_state(
                        db,
                        demo=demo,
                        has_data=has_data,
                        latest_data_at=latest_data_at,
                        error={"message": error_message},
                    ),
                }
            )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/history")
def coach_history(
    scope: str = "all",
    demo: bool = False,
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    if scope not in {"all", "active", "archive"}:
        raise HTTPException(status_code=422, detail="scope must be all, active or archive")
    chats = _chat_manager().get_chat_list(scope=scope)
    return {
        "chats": [
            {
                "id": c["id"],
                "title": c["title"],
                "date": c.get("updated_at"),
                "message_count": c.get("message_count", 0),
                "archived": bool(c.get("archived", False)),
                "preview": c.get("preview", ""),
            }
            for c in chats
        ],
        "operational_state": build_operational_state(
            db,
            demo=demo,
            has_data=latest_iso_from_database(db) is not None,
        ),
    }


@router.get("/history/{chat_id}")
def coach_history_detail(
    chat_id: str,
    demo: bool = False,
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    chat = _chat_manager().load_chat(chat_id)
    if chat is None:
        raise HTTPException(status_code=404, detail="chat not found")
    return {
        "id": chat["id"],
        "title": chat["title"],
        "archived": bool(chat.get("archived", False)),
        "created_at": chat.get("created_at"),
        "updated_at": chat.get("updated_at"),
        "messages": [
            {
                "role": m.get("role"),
                "content": m.get("content"),
                "timestamp": m.get("timestamp"),
            }
            for m in chat.get("messages", [])
        ],
        "operational_state": build_operational_state(
            db,
            demo=demo,
            has_data=latest_iso_from_database(db) is not None,
        ),
    }


@router.post("/chats/{chat_id}/rename")
def coach_chat_rename(chat_id: str, req: ChatRenameRequest) -> dict[str, Any]:
    manager = _chat_manager()
    try:
        updated = manager.update_chat_title(chat_id, req.title)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="chat not found")
    chat = manager.load_chat(chat_id)
    return {"id": chat_id, "title": chat["title"] if chat else req.title}


@router.post("/chats/{chat_id}/archive")
def coach_chat_archive(chat_id: str) -> dict[str, Any]:
    manager = _chat_manager()
    try:
        updated = manager.set_archived(chat_id, True)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid chat id")
    if not updated:
        raise HTTPException(status_code=404, detail="chat not found")
    return {"id": chat_id, "archived": True}


@router.post("/chats/{chat_id}/restore")
def coach_chat_restore(chat_id: str) -> dict[str, Any]:
    manager = _chat_manager()
    try:
        updated = manager.set_archived(chat_id, False)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid chat id")
    if not updated:
        raise HTTPException(status_code=404, detail="chat not found")
    return {"id": chat_id, "archived": False}


@router.delete("/chats/{chat_id}")
def coach_chat_delete(chat_id: str) -> dict[str, Any]:
    manager = _chat_manager()
    try:
        deleted = manager.delete_chat(chat_id)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid chat id")
    if not deleted:
        raise HTTPException(status_code=404, detail="chat not found")
    return {"id": chat_id, "deleted": True}


@router.get("/search")
def coach_search(
    q: str = "",
    scope: str = "all",
) -> dict[str, Any]:
    if scope not in {"all", "active", "archive"}:
        raise HTTPException(status_code=422, detail="scope must be all, active or archive")
    chats = _chat_manager().search_chats(q, scope=scope)
    return {
        "query": q,
        "chats": [
            {
                "id": c["id"],
                "title": c["title"],
                "date": c.get("updated_at"),
                "message_count": c.get("message_count", 0),
                "archived": bool(c.get("archived", False)),
                "preview": c.get("preview", ""),
            }
            for c in chats
        ],
    }


def _chunk(text: str) -> Iterator[str]:
    """Yield text in small word-group chunks for a streaming feel."""
    words = (text or "").split(" ")
    group = 4
    for i in range(0, len(words), group):
        piece = " ".join(words[i : i + group])
        yield piece if i + group >= len(words) else piece + " "


def _load_metrics_context(ai_tools: AITools) -> dict[str, Any]:
    try:
        metrics = ai_tools.get_performance_metrics()
    except Exception:
        return {}
    if not isinstance(metrics, dict):
        return {}
    return {
        "ctl": metrics.get("ctl"),
        "atl": metrics.get("atl"),
        "tsb": metrics.get("tsb"),
        "metrics_window_days": metrics.get("metrics_window_days"),
        "as_of_date": metrics.get("as_of_date"),
        **{key: metrics[key] for key in (
            "source", "snapshot_id", "revision", "observed_at_utc", "capture_mode",
        ) if key in metrics},
    }


def _save_decision(
    db: Database,
    final: str,
    *,
    chat_id: str,
    message_id: str,
    decision_event_id: str,
    load_metrics_context: dict[str, Any] | None = None,
    evidence_gate: dict[str, Any] | None = None,
    proposal_actions: tuple[str, ...] = (),
) -> None:
    """Persist one coach decision with Agent Log v2 explainability metadata.

    A coach-chat turn is always a ``coach_request`` decision. Its scope is the
    widest zone its saved proposals may touch (advice-only turns affect only
    today), and its outcome snapshot says whether the turn proposed a product
    change (``proposed``) or deliberately changed nothing (``no_change``).
    The API later refreshes the outcome from the proposal lifecycle.
    """
    try:
        gate = dict(evidence_gate or {})
        if gate.get("outcome") == "replaced":
            codes = ", ".join(str(code) for code in gate.get("reason_codes") or [])
            decision = CoachDecision(
                "Monitor",
                f"Evidence gate отклонил вывод коуча: {codes or 'reason unavailable'}.",
            )
        else:
            # "pass" and a soft "data_gap" (unverifiable claim, answer delivered)
            # both keep the normal decision; the gap is recorded in narrative_gate.
            decision = build_coach_decision(final, db=db)
        load_metrics_context = load_metrics_context or {}
        record_agent_decision(
            db,
            decision_type=decision.decision_type,
            reason=decision.reason,
            workout_id=decision.workout_id,
            chat_id=chat_id,
            message_id=message_id,
            decision_event_id=decision_event_id,
            metrics_window_days=load_metrics_context.get("metrics_window_days"),
            as_of_date=load_metrics_context.get("as_of_date"),
            narrative_gate=evidence_gate,
            trigger="coach_request",
            trigger_source=f"coach:{chat_id}:{message_id}",
            scope=scope_for_proposal_actions(proposal_actions),
            outcome="proposed" if proposal_actions else "no_change",
            revisit_reason=(
                PROPOSAL_RESOLVED if proposal_actions else NO_REVISIT_REQUIRED
            ),
        )
    except Exception:
        # Decision logging must not block the coach answer delivery.
        return
