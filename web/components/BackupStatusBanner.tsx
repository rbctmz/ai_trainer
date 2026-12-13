"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import useSWR from "swr";
import { fetcher, postJSON } from "@/lib/api";
import type { BackupStatus, CloudBackupStatus } from "@/lib/types";

function timeLabel(value: string | null): string {
  if (!value) return "время не указано";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "время не указано"
    : date.toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
}

function needsMaintenance(status: BackupStatus) {
  return status.reason_code === "backup_retention_failed" || status.reason_code === "backup_reset_pins_unknown";
}

export function BackupStatusView({ status, loading = false, pending = false, retryError = false, onRetry }: {
  status: BackupStatus | null;
  loading?: boolean;
  pending?: boolean;
  retryError?: boolean;
  onRetry?: () => void;
}) {
  if (loading) return <p className="mb-4 text-xs text-ink-faint" role="status">Проверяем состояние резервной копии…</p>;
  if (status?.state === "disabled") {
    return <p className="mb-4 text-xs text-ink-faint" data-testid="backup-status">Автоматические резервные копии выключены.</p>;
  }
  const ready = status?.state === "ready";
  const degraded = status?.state === "degraded";
  const maintenance = ready && needsMaintenance(status);
  return (
    <aside
      className={`mb-4 rounded-xl border p-3 text-sm ${ready ? "border-surface-border bg-surface text-ink-soft" : "border-tone-warning/40 bg-tone-warning/5 text-ink"}`}
      aria-label="Резервная копия"
      role="status"
      data-testid="backup-status"
    >
      <p className="font-medium">
        {ready ? "Резервная копия проверена." : degraded ? "Данные сохранены, резервная копия не обновлена." : "Состояние резервной копии неизвестно."}
      </p>
      <p className="mt-1 text-xs text-ink-soft">
        {status?.last_snapshot_at
          ? `Последняя проверенная копия: ${timeLabel(status.last_snapshot_at)}.`
          : "Время последней проверенной копии неизвестно."}
        {ready && status.last_checked_at ? ` Проверка: ${timeLabel(status.last_checked_at)}.` : ""}
      </p>
      {maintenance ? <p className="mt-2 text-xs text-ink-soft">Резервная копия сохранена. Очистка старых копий приостановлена; требуется проверка.</p> : null}
      {(!ready || maintenance) && onRetry ? (
        <button type="button" onClick={onRetry} disabled={pending}
          className="mt-2 rounded-lg border border-surface-border px-3 py-2 text-xs font-medium text-ink transition hover:bg-surface-muted disabled:cursor-wait disabled:opacity-60">
          {pending ? "Проверяем резервную копию…" : "Повторить проверку резервной копии"}
        </button>
      ) : null}
      {retryError ? <p className="mt-2 text-xs text-tone-warning">Не удалось проверить копию. Данные сохранять повторно не нужно.</p> : null}
    </aside>
  );
}

export function CloudBackupStatusView({ status, loading = false }: {
  status: CloudBackupStatus | null;
  loading?: boolean;
}) {
  if (loading) return <p className="mb-4 text-xs text-ink-faint" role="status">Проверяем состояние облачной копии…</p>;
  if (status?.state === "disabled") {
    return <p className="mb-4 text-xs text-ink-faint" data-testid="cloud-backup-status">Облачные резервные копии выключены.</p>;
  }
  const ready = status?.state === "ready";
  const warning = !ready || Boolean(status?.drill_warning);
  const heading = status?.state === "ready" ? "Облачная копия проверена."
    : status?.state === "stale" ? "Облачная копия устарела."
    : status?.state === "degraded" ? "Облачную копию не удалось обновить."
    : "Состояние облачной копии неизвестно.";
  return <aside
    className={`mb-4 rounded-xl border p-3 text-sm ${warning ? "border-tone-warning/40 bg-tone-warning/5 text-ink" : "border-surface-border bg-surface text-ink-soft"}`}
    aria-label="Облачная резервная копия" role="status" data-testid="cloud-backup-status"
  >
    <p className="font-medium">{heading}</p>
    <p className="mt-1 text-xs text-ink-soft">
      {status?.last_verified_at
        ? `Чтение из облака проверено: ${timeLabel(status.last_verified_at)}.`
        : "Время последней проверенной облачной копии неизвестно."}
    </p>
    {status?.last_covered_check_at ? <p className="mt-1 text-xs text-ink-soft">
      Локальные данные проверены: {timeLabel(status.last_covered_check_at)}. Более поздние изменения могут не входить в эту копию.
    </p> : null}
    <p className="mt-1 text-xs text-ink-soft">
      {status?.last_drill_at
        ? `Восстановление проверено: ${timeLabel(status.last_drill_at)}.`
        : "Восстановление из облака ещё не подтверждено."}
    </p>
    {status?.drill_warning ? <p className="mt-2 text-xs text-tone-warning">
      {status.drill_warning === "cloud_drill_failed"
        ? "Проверка восстановления из облака не завершена."
        : "Пора проверить восстановление из облака."}
    </p> : null}
  </aside>;
}

type BackupStatusesValue = {
  local: BackupStatus | null;
  localError: boolean;
  localLoading: boolean;
  cloud: CloudBackupStatus | null;
  cloudError: boolean;
  cloudLoading: boolean;
  pending: boolean;
  retryError: boolean;
  retry: () => void;
};

const BackupStatusContext = createContext<BackupStatusesValue | null>(null);

/**
 * Single owner of backup-status subscriptions (#873/#875): one SWR cache
 * entry per endpoint, one `backup-status-changed` listener and one bounded
 * retry handler, shared by the layout strip and the Settings section.
 */
export function BackupStatusProvider({ children }: { children: ReactNode }) {
  const { data, error, isLoading, mutate } = useSWR<BackupStatus>("/api/backup/status", fetcher, {
    refreshInterval: 60_000, errorRetryInterval: 60_000,
  });
  const { data: cloudData, error: cloudError, isLoading: cloudLoading, mutate: mutateCloud } = useSWR<CloudBackupStatus>("/api/backup/cloud/status", fetcher, {
    refreshInterval: 60_000, errorRetryInterval: 60_000,
  });
  const [pending, setPending] = useState(false);
  const [retryError, setRetryError] = useState(false);
  const checking = useRef(false);
  useEffect(() => {
    const refresh = () => { void mutate(); void mutateCloud(); };
    window.addEventListener("backup-status-changed", refresh);
    return () => window.removeEventListener("backup-status-changed", refresh);
  }, [mutate, mutateCloud]);

  const value = useMemo<BackupStatusesValue>(() => {
    async function retry() {
      if (checking.current) return;
      checking.current = true;
      setPending(true);
      setRetryError(false);
      try {
        const checked = await postJSON<BackupStatus>("/api/backup/check", {});
        setRetryError(checked.state === "degraded");
        await mutate(checked, { revalidate: false });
      } catch {
        setRetryError(true);
        await mutate().catch(() => undefined);
      } finally {
        checking.current = false;
        setPending(false);
      }
    }
    return {
      local: error ? null : data ?? null,
      localError: Boolean(error),
      localLoading: isLoading && !error,
      cloud: cloudError ? null : cloudData ?? null,
      cloudError: Boolean(cloudError),
      cloudLoading: cloudLoading && !cloudError,
      pending,
      retryError,
      retry,
    };
  }, [data, error, isLoading, cloudData, cloudError, cloudLoading, pending, retryError, mutate]);

  return <BackupStatusContext.Provider value={value}>{children}</BackupStatusContext.Provider>;
}

export function useBackupStatuses(): BackupStatusesValue {
  const value = useContext(BackupStatusContext);
  if (!value) throw new Error("useBackupStatuses must be used inside BackupStatusProvider");
  return value;
}

function backupCauses(local: BackupStatus | null, localError: boolean, cloud: CloudBackupStatus | null, cloudError: boolean): string[] {
  const causes: string[] = [];
  if (localError) {
    causes.push("Состояние локальной копии неизвестно");
  } else if (local) {
    if (local.state === "degraded") causes.push("Локальная копия не обновлена");
    else if (local.state !== "ready" && local.state !== "disabled") causes.push("Состояние локальной копии неизвестно");
    if (needsMaintenance(local)) causes.push("Очистка копий приостановлена");
  }
  if (cloudError) {
    causes.push("Состояние облачной копии неизвестно");
  } else if (cloud) {
    if (cloud.state === "stale") causes.push("Облако устарело");
    else if (cloud.state === "degraded") causes.push("Облачную копию не удалось обновить");
    else if (cloud.state !== "ready" && cloud.state !== "disabled") causes.push("Состояние облачной копии неизвестно");
    if (cloud.drill_warning === "cloud_drill_failed") causes.push("Проверка восстановления не завершена");
    else if (cloud.drill_warning === "cloud_drill_due") causes.push("Пора проверить восстановление из облака");
  }
  return causes;
}

function knownStateLabel(state: string | undefined): string {
  return state === "ready" ? "проверена" : "выключена";
}

/**
 * Compact global strip (#875, вариант А): problems stay visible as one line
 * naming every cause, details and the retry action live in Настройки.
 * Full cards never render in the layout anymore.
 */
export function BackupStatusStrip() {
  const pathname = usePathname();
  const { local, localError, localLoading, cloud, cloudError, cloudLoading, pending } = useBackupStatuses();

  // На самой странице Настроек полные карточки уже видны — строка не дублирует их.
  if (pathname?.startsWith("/settings")) return null;

  const causes = backupCauses(local, localError, cloud, cloudError);
  if (causes.length > 0) {
    const summary = causes.join(" · ");
    return (
      <Link
        href="/settings#backups"
        aria-label={`${causes.join(". ")}. Открыть настройки резервных копий`}
        data-testid="backup-status-strip"
        className="mb-3 flex items-center gap-2 rounded-lg border border-tone-warning/40 bg-tone-warning/5 px-3 py-2 text-sm text-ink transition hover:bg-tone-warning/10 focus-visible:outline focus-visible:outline-accent"
      >
        <span aria-hidden="true">⚠</span>
        <span>
          {summary}
          {pending ? <span className="text-xs text-ink-faint"> · проверка локальной копии…</span> : null}
        </span>
        <span aria-hidden="true" className="ml-auto whitespace-nowrap text-xs text-ink-soft">Настройки →</span>
      </Link>
    );
  }

  if (pending) {
    return (
      <p className="mb-3 text-xs text-ink-faint" role="status" data-testid="backup-status-strip">
        Проверяем резервную копию…
      </p>
    );
  }

  if (localLoading || cloudLoading || !local || !cloud) {
    return (
      <p className="mb-3 text-xs text-ink-faint" role="status" data-testid="backup-status-strip">
        Проверяем состояние резервных копий…
      </p>
    );
  }

  return (
    <Link
      href="/settings#backups"
      data-testid="backup-status-strip"
      className="mb-3 block rounded py-1 text-sm text-ink-soft transition hover:text-ink focus-visible:outline focus-visible:outline-accent"
    >
      Резервные копии · локальная {knownStateLabel(local.state)} · облачная {knownStateLabel(cloud.state)}
    </Link>
  );
}
