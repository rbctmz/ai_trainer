"use client";

import { useEffect, useMemo, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { fetcher, postJSON } from "@/lib/api";
import { useTodayAutoSync, todayPolicyMessage, formatSourceCheck } from "./useTodayAutoSync";
import { syncSourceLabel } from "@/lib/sourceLabels";
import {
  RecoveryCapture,
  SyncJobResponse,
  SyncProvidersResponse,
  SyncProviderTestResponse,
  SyncSource,
} from "@/lib/types";

type SyncControlProps = {
  onDone?: () => void;
  detailed?: boolean;
  placement?: "today";
};

// Issue #838: explicit full-reload windows. `null` keeps the default
// incremental sync (cursors only); a number forces a full reload of that
// period on the server (`services/sync.py` treats `days` as "full").
const SYNC_RANGE_OPTIONS = [7, 14, 30, 60, 90] as const;

export function SyncControl({ onDone, detailed = false, placement }: SyncControlProps) {
  const today = placement === "today";
  const automatic = useTodayAutoSync(today);
  const { data, error } = useSWR<SyncProvidersResponse>("/api/sync/providers", fetcher);
  const { mutate } = useSWRConfig();
  const [chosenSource, setChosenSource] = useState<SyncSource | null>(null);
  const [syncDays, setSyncDays] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [probeMessage, setProbeMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!today && data && chosenSource === null) {
      setChosenSource(data.recommended_source);
    }
  }, [data, chosenSource, today]);

  const selectedSource = today ? data?.recommended_source : chosenSource;
  const selectedProvider = useMemo(
    () => data?.providers.find((provider) => provider.source === selectedSource) ?? null,
    [data, selectedSource],
  );
  const hasConfiguredProvider = Boolean(data?.providers.some((provider) => provider.configured));
  const canSync = Boolean(selectedProvider?.configured && !busy && !automatic.busy);

  async function sync() {
    if (!selectedSource || !canSync || (today && !automatic.claimManual())) return;
    setBusy(true);
    setMessage(today ? "Запускаем синхронизацию…" : null);
    try {
      const payload = syncDays === null
        ? { source: selectedSource }
        : { source: selectedSource, days: syncDays };
      const showJob = (job: SyncJobResponse) => setMessage(formatSyncJob(job, selectedSource, today));
      const started = await postJSON<SyncJobResponse>("/api/sync", payload);
      showJob(started);
      const final = isTerminalSyncState(started.sync_state)
        ? started
        : await waitForSyncJob(showJob);
      if (final.sync_state !== "failed") {
        onDone?.();
        void mutate(() => true);
      }
    } catch (caught) {
      setMessage(caught instanceof Error ? caught.message : "Ошибка синхронизации");
    } finally {
      setBusy(false);
      if (today) void automatic.refreshStatus();
      else window.setTimeout(() => setMessage(null), 6000);
    }
  }

  async function testIntervalsConnection() {
    setProbeMessage(null);
    try {
      const result = await postJSON<SyncProviderTestResponse>("/api/sync/providers/intervals/test", {});
      const calendars =
        result.calendar_count === null ? "" : ` · календарей: ${result.calendar_count}`;
      setProbeMessage(`Intervals.icu доступен${calendars}`);
    } catch (caught) {
      setProbeMessage(
        caught instanceof Error ? caught.message : "Не удалось проверить Intervals.icu",
      );
    }
  }

  if (today) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button
          type="button"
          onClick={sync}
          disabled={!canSync}
          className="min-h-10 rounded-lg border border-surface-border bg-surface px-3 py-1.5 text-sm font-medium text-ink transition hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-60"
        >
          {busy || automatic.busy ? "Синхронизация…" : "Обновить данные"}
        </button>
        {selectedProvider?.configured ? (
          <span className="text-xs text-ink-soft">{selectedProvider.label}</span>
        ) : null}
        {automatic.policy ? (
          <label className="flex min-h-10 items-center gap-1.5 text-xs text-ink-soft">
            <input type="checkbox" checked={automatic.policy.enabled}
              onChange={event => void automatic.setEnabled(event.target.checked)}
              disabled={automatic.saving || automatic.busy || busy} />
            Автообновление
          </label>
        ) : null}
        {automatic.policy?.last_success_at ? (
          <span className="text-xs text-ink-soft">
            Последняя успешная проверка {syncSourceLabel(automatic.policy.source)}: {formatSourceCheck(automatic.policy.last_success_at)}
          </span>
        ) : null}
        <p role="status" className="basis-full text-sm text-ink-soft empty:absolute sm:basis-auto">
          {message ?? automatic.message ?? todayPolicyMessage(automatic.policy) ?? (error
            ? "Не удалось проверить настройки источников."
            : data && !selectedProvider?.configured ? "Источник данных не настроен." : null)}
        </p>
      </div>
    );
  }

  if (detailed) {
    return (
      <div className="mt-5 space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          {data?.providers.map((provider) => {
            const selected = provider.source === selectedSource;
            return (
              <button
                key={provider.source}
                type="button"
                onClick={() => setChosenSource(provider.source)}
                className={[
                  "rounded-xl border p-4 text-left transition",
                  selected
                    ? "border-accent bg-accent/10"
                    : "border-surface-border bg-surface-muted hover:border-ink-faint",
                ].join(" ")}
                aria-pressed={selected}
              >
                <span className="block text-sm font-semibold text-ink">{provider.label}</span>
                <span
                  className={[
                    "mt-1 block text-xs",
                    provider.configured ? "text-tone-success" : "text-ink-faint",
                  ].join(" ")}
                >
                  {provider.configured ? "Настроен" : "Не настроен"}
                </span>
                <span className="mt-1 block text-[11px] text-ink-faint">
                  {provider.description}
                </span>
              </button>
            );
          })}
        </div>

        {error ? (
          <p className="text-xs text-tone-danger">Не удалось проверить настройки источников.</p>
        ) : null}
        {data && !hasConfiguredProvider ? (
          <p className="rounded-lg border border-tone-warning/30 bg-tone-warning/10 p-3 text-left text-xs text-ink-soft">
            Настройте источник данных в локальном <code>.env</code>. Для
            Intervals.icu добавьте <code>INTERVALS_ICU_API_KEY</code> и задайте{" "}
            <code>PRIMARY_ACTIVITY_SOURCE=intervals</code>. Garmin Connect можно
            подключить дополнительно.
          </p>
        ) : null}

        <div className="rounded-xl border border-surface-border bg-surface-muted/60 p-3 text-left">
          <label className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
            <span className="font-medium">Период синхронизации</span>
            <select
              aria-label="Период синхронизации"
              value={syncDays ?? ""}
              onChange={(event) => {
                const value = event.target.value;
                setSyncDays(value === "" ? null : Number(value));
              }}
              disabled={busy}
              className="rounded-lg border border-surface-border bg-surface px-2 py-1.5 text-xs font-medium text-ink-soft disabled:opacity-50"
            >
              <option value="">Обычная (только новое)</option>
              {SYNC_RANGE_OPTIONS.map((days) => (
                <option key={days} value={days}>
                  Полная за {days} дней
                </option>
              ))}
            </select>
          </label>
          {syncDays !== null ? (
            <p className="mt-2 text-[11px] text-tone-warning">
              Полная перезагрузка: данные за {syncDays} дней будут запрошены заново. Обычно это
              не нужно — обычная синхронизация догружает только пропущенное.
            </p>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-center gap-3">
          <button
            type="button"
            onClick={sync}
            disabled={!canSync}
            className="rounded-lg border border-surface-border px-5 py-2 text-sm font-medium text-ink-soft transition hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy
              ? "Синхронизирую…"
              : syncDays === null
                ? `🔄 Синхронизировать ${selectedProvider?.label ?? "данные"}`
                : `🔄 Перезагрузить ${syncDays} дн. · ${selectedProvider?.label ?? "данные"}`}
          </button>
          {selectedSource === "intervals" && selectedProvider?.configured ? (
            <button
              type="button"
              onClick={testIntervalsConnection}
              className="rounded-lg px-4 py-2 text-sm font-medium text-accent transition hover:bg-accent/10"
            >
              Проверить подключение
            </button>
          ) : null}
        </div>
        {message ? <p className="text-xs text-ink-faint">{message}</p> : null}
        {probeMessage ? <p className="text-xs text-ink-soft">{probeMessage}</p> : null}
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {message ? (
        <span className="basis-full text-xs text-ink-faint sm:basis-auto">{message}</span>
      ) : null}
      <select
        aria-label="Источник синхронизации"
        value={selectedSource ?? ""}
        onChange={(event) => setChosenSource(event.target.value as SyncSource)}
        disabled={!data || busy}
        className="rounded-lg border border-surface-border bg-surface px-2 py-1.5 text-xs font-medium text-ink-soft disabled:opacity-50"
      >
        {data?.providers.map((provider) => (
          <option key={provider.source} value={provider.source} disabled={!provider.configured}>
            {provider.label}
            {provider.configured ? "" : " · не настроен"}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={sync}
        disabled={!canSync}
        className="rounded-lg border border-surface-border px-3 py-1.5 text-sm font-medium text-ink-soft transition hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-50"
        title={
          selectedProvider
            ? `Синхронизировать с ${selectedProvider.label}`
            : "Выберите источник синхронизации"
        }
      >
        {busy ? "Синхронизирую…" : "🔄 Синк"}
      </button>
    </div>
  );
}

async function waitForSyncJob(
  onUpdate: (job: SyncJobResponse) => void,
): Promise<SyncJobResponse> {
  for (let attempt = 0; attempt < 240; attempt += 1) {
    const job = await fetcher<SyncJobResponse>("/api/sync");
    onUpdate(job);
    if (isTerminalSyncState(job.sync_state)) return job;
    await delay(2000);
  }
  throw new Error("Синхронизация всё ещё выполняется. Проверьте статус позже.");
}

// Issue #562 M5: readback вердикта capture. Читается только публичный блок;
// идентификаторы рана и job'а, сырой error и служебные поля в UI не попадают.
const RECOVERY_CAPTURE_STATUS_LABELS: Record<string, string> = {
  saved_before_load: "снимок готовности сохранён до нагрузки",
  saved_too_late: "снимок готовности сохранён после начала активности",
  activity_start_missing: "нет данных о времени старта активности",
  ineligible: "снимок сохранён, но не пригоден для оценки перед нагрузкой",
  capture_failed: "снимок готовности не сохранён",
};

const RECOVERY_CAPTURE_UNKNOWN_STATUS = "состояние снимка готовности неизвестно";
const RECOVERY_CAPTURE_UNKNOWN_TIME = "время не определено";
const RECOVERY_CAPTURE_UNKNOWN_REASON = "причина не уточнена";

// Проблемные состояния: только для них пользователю важна безопасная причина.
const RECOVERY_CAPTURE_PROBLEM_STATUSES = new Set([
  "saved_too_late",
  "activity_start_missing",
  "ineligible",
  "capture_failed",
]);

const RECOVERY_CAPTURE_REASON_LABELS: Record<string, string> = {
  low_confidence: "недостаточно уверенности в данных",
  stale_snapshot: "данные устарели",
  stale_factor: "часть факторов устарела",
  missing_score: "нет оценки готовности",
  missing_as_of: "не указана дата оценки",
  future_factor: "есть измерение из будущего",
  invalid_timezone: "некорректная таймзона атлета",
  activity_start_missing: "нет времени старта активности",
  snapshot_capture_failed: "сбой при сохранении снимка",
  activity_lookup_failed: "не удалось прочитать активности дня",
  unparsable_observed_at: "нечитаемое время наблюдения",
};

// Серверное предупреждение о сбое capture приходит как
// «⚠️ Recovery snapshot capture: <код>». В UI показываем человеко-читаемую
// причину; устойчивый код остаётся в payload и в notices контракта.
const RECOVERY_CAPTURE_NOTICE_PREFIX = "⚠️ Recovery snapshot capture:";
const RECOVERY_CAPTURE_NOTICE_LABEL = "⚠️ Снимок готовности:";

function recoveryCaptureNoticeCode(notice: string): string {
  const text = notice.trim();
  if (!text.startsWith(RECOVERY_CAPTURE_NOTICE_PREFIX)) return "";
  return text.slice(RECOVERY_CAPTURE_NOTICE_PREFIX.length).trim();
}

function formatSyncNotice(notice: string): string {
  const text = notice.trim();
  const code = recoveryCaptureNoticeCode(text);
  if (code.length === 0) return text;
  const label = RECOVERY_CAPTURE_REASON_LABELS[code];
  // Неизвестный код не прячем и не выдумываем причину — оставляем текст как есть.
  return label ? `${RECOVERY_CAPTURE_NOTICE_LABEL} ${label}` : text;
}

// Отказ capture уже объяснён структурным readback-блоком («Снимок готовности») в
// той же строке. Если серверное предупреждение несёт ровно ту же причину, что и
// блок, оно дублирует объяснение — такое предупреждение из строки убираем и
// оставляем один видимый источник. Любые другие notices сохраняются.
function isDuplicateCaptureNotice(
  notice: string,
  capture: RecoveryCapture | null | undefined,
): boolean {
  if (!capture || capture.status !== "capture_failed") return false;
  const reason = typeof capture.reason === "string" ? capture.reason.trim() : "";
  if (reason.length === 0) return false;
  const code = recoveryCaptureNoticeCode(notice);
  return code.length > 0 && code === reason;
}

function formatRecoveryCaptureTime(value: RecoveryCapture["observed_at_local"]): string {
  if (typeof value !== "string" || value.trim().length === 0) {
    return RECOVERY_CAPTURE_UNKNOWN_TIME;
  }
  // Время атлета приходит ISO-строкой со смещением: разбираем текст, чтобы
  // показ не зависел от таймзоны браузера.
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(value.trim());
  if (!match) return RECOVERY_CAPTURE_UNKNOWN_TIME;
  return `${match[3]}.${match[2]} ${match[4]}:${match[5]}`;
}

function formatRecoveryCaptureReason(reason: RecoveryCapture["reason"]): string {
  if (typeof reason !== "string" || reason.trim().length === 0) {
    return RECOVERY_CAPTURE_UNKNOWN_REASON;
  }
  return RECOVERY_CAPTURE_REASON_LABELS[reason.trim()] ?? RECOVERY_CAPTURE_UNKNOWN_REASON;
}

function formatRecoveryCapture(capture: RecoveryCapture | null | undefined): string {
  if (!capture || typeof capture.status !== "string" || capture.status.trim().length === 0) {
    return "";
  }
  const status = capture.status.trim();
  const label = RECOVERY_CAPTURE_STATUS_LABELS[status] ?? RECOVERY_CAPTURE_UNKNOWN_STATUS;
  const time = formatRecoveryCaptureTime(capture.observed_at_local);
  const reason = RECOVERY_CAPTURE_PROBLEM_STATUSES.has(status)
    ? ` · ${formatRecoveryCaptureReason(capture.reason)}`
    : "";
  return ` · Снимок готовности: ${label}, ${time}${reason}`;
}

function isTerminalSyncState(state: string): boolean {
  return state === "succeeded" || state === "partial" || state === "failed";
}

function formatSyncJob(job: SyncJobResponse, fallbackSource: SyncSource, today: boolean): string {
  const label = syncSourceLabel(job.source ?? fallbackSource);
  if (job.sync_state === "running") {
    const progress = job.progress;
    if (today && (progress?.percent ?? 0) >= 100) return "Завершаем синхронизацию…";
    if (progress?.message) {
      const prefix = Number.isFinite(progress.percent) ? `${progress.percent}% · ` : "";
      return `${prefix}${progress.message}`;
    }
    return job.reused
      ? `Синхронизация ${label} уже выполняется…`
      : `Синхронизация ${label} запущена…`;
  }

  if (job.sync_state === "failed") {
    return job.error?.message || `Ошибка синхронизации ${label}`;
  }

  const result = job.result;
  if (result) {
    const detail = result.counts
      ? ` +${result.counts.new} новых, ${result.counts.updated} обновлено`
      : "";
    const notices =
      job.sync_state === "partial"
        ? formatSyncNotices(result.notices, result.recovery_capture)
        : "";
    const capture = formatRecoveryCapture(result.recovery_capture);
    return (result.title || `Синхронизация ${label} завершена`) + detail + notices + capture;
  }

  return job.sync_state === "partial"
    ? `Синхронизация ${label} завершена частично`
    : `Синхронизация ${label} завершена`;
}

function formatSyncNotices(
  notices: string[] | undefined,
  capture: RecoveryCapture | null | undefined,
): string {
  const actionable = (notices ?? [])
    .map((notice) => notice.trim())
    .filter((notice) => notice.length > 0 && !isDuplicateCaptureNotice(notice, capture))
    .map(formatSyncNotice)
    .slice(0, 2);
  return actionable.length > 0 ? ` · ${actionable.join(" · ")}` : "";
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}
