"use client";

import { useState } from "react";
import type { ReconResponse } from "@/lib/types";
import { workoutLabel } from "@/components/today/displayText";

function activityLabel(item: ReconResponse["rows"][number]["candidate_activities"][number]) {
  const start = item.started_at_utc;
  const stamp = start && /(?:Z|[+-]\d{2}:?\d{2})$/i.test(start) ? Date.parse(start) : NaN;
  const time = Number.isFinite(stamp)
    ? new Date(stamp).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) + " · "
    : "";
  return `${time}${item.name} · ${workoutLabel(item.sport)} · ${item.duration_minutes} мин · ${item.tss} TSS`;
}

const roleNames = {
  off: "Отдых", race: "Старт", activation: "Активация", recovery: "Восстановительная",
  easy: "Лёгкая", quality: "Качественная", long: "Длительная",
};

export const ACTUAL_ROLE_OPTIONS = [
  "off",
  "race",
  "activation",
  "recovery",
  "easy",
  "quality",
  "long",
] as const;

export function ConfirmMatchControl({
  row,
  busy,
  onConfirm,
  today = false,
}: {
  row: ReconResponse["rows"][number];
  busy: boolean;
  today?: boolean;
  onConfirm: (role: string | null, activityIds: string[]) => void;
}) {
  const labels = row.candidate_activities.map(activityLabel);
  // Today starts with no role or selected activities. Planning keeps its defaults.
  // #401 review P1: the executed role is user-supplied evidence, never silently
  // copied from the plan. The selector is prefilled with the planned role (the
  // sensible default the user sees), but the confirm click carries the explicit
  // choice — change it if the session was executed at a different intensity.
  //
  // Candidate selection: confirming must never silently attach every activity
  // of the day to one session. A matched row confirms its existing activities;
  // rows without a match pre-check the candidate only when it is unique. When
  // several same-sport activities exist, require the athlete to select the
  // exact set explicitly. The click must always carry a non-empty set — the API
  // rejects confirm without activities — so an empty selection disables the
  // button instead of sending a doomed request.
  const [role, setRole] = useState<string>(today ? "" : row.role ?? "");
  const sameSportCandidateIds = row.candidate_activities
    .filter((item) => item.sport === row.sport)
    .map((item) => item.activity_id);
  const initiallySelectedIds = row.actual_activity_ids.length
    ? row.actual_activity_ids
    : sameSportCandidateIds.length === 1
      ? sameSportCandidateIds
      : [];
  const [selectedIds, setSelectedIds] = useState<string[]>(today ? [] : initiallySelectedIds);
  const showCandidatePicker =
    row.actual_activity_ids.length === 0 && row.candidate_activities.length > 0;

  function toggleActivity(activityId: string) {
    setSelectedIds((current) =>
      current.includes(activityId)
        ? current.filter((id) => id !== activityId)
        : [...current, activityId],
    );
  }

  return (
    <div className="mt-2 space-y-1.5">
      {showCandidatePicker ? (
        <div className="space-y-1 rounded border border-surface-border bg-surface/60 px-2 py-1.5">
          {row.candidate_activities.map((item, index) => (
            <label
              key={item.activity_id}
              className="flex min-h-10 items-center gap-2 break-words text-sm text-ink"
            >
              <input
                type="checkbox"
                checked={selectedIds.includes(item.activity_id)}
                onChange={() => toggleActivity(item.activity_id)}
                disabled={busy}
              />
              <span className="min-w-0 break-words">
                {labels[index]}
                {labels.indexOf(labels[index]) !== labels.lastIndexOf(labels[index]) ? <small className="block">Запись {item.activity_id}</small> : null}
              </span>
            </label>
          ))}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-1.5">
      <select
        value={role}
        onChange={(event) => setRole(event.target.value)}
        disabled={busy}
        aria-label="Роль факта"
        className="min-h-10 max-w-full rounded border border-surface-border bg-surface px-2 py-1 text-sm text-ink disabled:opacity-40"
      >
        <option value="">{today ? "Тип нагрузки не указан" : "Роль факта…"}</option>
        {ACTUAL_ROLE_OPTIONS.map((option) => (
          <option key={option} value={option}>
            {today ? roleNames[option] : option}
          </option>
        ))}
      </select>
        <button
          type="button"
          data-target-action="primary"
          onClick={() => onConfirm(role || null, selectedIds)}
          disabled={busy || selectedIds.length === 0}
          className={today
            ? "min-h-10 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-accent-foreground disabled:opacity-50"
            : "rounded border border-tone-success/30 px-2 py-1 text-[11px] text-tone-success disabled:opacity-40"}
        >
          {today ? "Подтвердить связь" : "Подтвердить"}
        </button>
      </div>
    </div>
  );
}
