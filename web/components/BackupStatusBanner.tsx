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
      {maintenance && status.reason_code === "backup_retention_failed" ? (
        <p className="mt-2 text-xs text-ink-soft">
          Очистка старых копий не завершена. Приложение повторит очистку автоматически.
          Если сообщение остаётся, проверьте права доступа к папке копий.
        </p>
      ) : null}
      {maintenance && status.reason_code === "backup_reset_pins_unknown" ? (
        <p className="mt-2 text-xs text-tone-warning">
          Очистка старых копий приостановлена. Не удалось определить, какие копии защищены от удаления.
          Не удаляйте их вручную.
        </p>
      ) : null}
      {(!ready || maintenance) && onRetry ? (
        <>
          <p className="mt-2 text-xs text-ink-soft">
            Если данные изменились, проверка создаст локальную копию. Затем запустится очистка старых копий. Отправка в облако выполняется отдельно.
          </p>
          <button type="button" onClick={onRetry} disabled={pending}
            className="mt-2 rounded-lg border border-surface-border px-3 py-2 text-xs font-medium text-ink transition hover:bg-surface-muted disabled:cursor-wait disabled:opacity-60">
            {pending ? "Проверяем резервную копию…" : "Повторить проверку резервной копии"}
          </button>
        </>
      ) : null}
      {retryError ? <p className="mt-2 text-xs text-tone-warning">Не удалось проверить копию. Данные сохранять повторно не нужно.</p> : null}
    </aside>
  );
}

function cloudGuidance(status: CloudBackupStatus | null) {
  if (status?.state === "ready") return null;
  if (status?.state === "stale") {
    return "Облако обновляется по расписанию. Дождитесь следующей отправки. Если время проверки не меняется, проверьте расписание.";
  }
  switch (status?.reason_code) {
    case "cloud_network_failed":
    case "cloud_timeout":
      return "Если сообщение остаётся, проверьте подключение к интернету и расписание отправки.";
    case "cloud_auth_failed":
    case "cloud_credentials_unavailable":
      return "Проверьте доступ приложения к облачному хранилищу.";
    case "cloud_local_backup_unavailable":
      return "Сначала проверьте локальную копию в разделе выше.";
    default:
      return "Если сообщение остаётся, проверьте настройки и расписание облачного копирования на сервере.";
  }
}

function storageLabel(bytes: number) {
  const format = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
  if (bytes < 1_000_000) return `${format.format(bytes)} Б`;
  if (bytes < 1_000_000_000) return `${format.format(bytes / 1_000_000)} МБ`;
  // Keep the displayed GB below the next boundary until it is actually reached.
  return `${format.format(Math.floor(bytes / 10_000_000) / 100)} ГБ`;
}

function CloudStorageView({ usage }: { usage: CloudBackupStatus["storage_usage"] }) {
  if (!usage) return <p className="mt-2 text-xs text-ink-soft">Объём облачных копий пока неизвестен.</p>;
  return <div className="mt-3 border-t border-surface-border pt-3">
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
      <p className="font-medium text-ink">Объём облачных копий</p>
      <p className="text-base font-semibold tabular-nums text-ink">{storageLabel(usage.bytes_used)}</p>
    </div>
    <p className="mt-1 text-xs text-ink-soft">Последний замер — {timeLabel(usage.measured_at)}</p>
    {usage.warning ? <p className="mt-2 rounded-lg border border-tone-warning/40 bg-tone-warning/5 p-2 text-ink">
      <strong>Достигнут порог 5 ГБ.</strong> Проверьте расходы в Cloud.ru. Резервное копирование продолжится.
    </p> : null}
  </div>;
}

export function CloudBackupStatusView({ status, loading = false }: {
  status: CloudBackupStatus | null;
  loading?: boolean;
}) {
  if (loading) return <p className="mb-4 text-xs text-ink-faint" role="status">Проверяем состояние облачной копии…</p>;
  if (status?.state === "disabled") {
    return <p className="mb-4 text-xs text-ink-faint" data-testid="cloud-backup-status">Облачные резервные копии выключены.</p>;
  }
  const warning = (status?.state !== "ready" && status?.state !== "stale") || status?.drill_warning === "cloud_drill_failed";
  const guidance = cloudGuidance(status);
  const heading = status?.state === "ready" ? "Облачная копия проверена."
    : status?.state === "stale" ? "Актуальность облачной копии пока не подтверждена."
    : status?.state === "degraded" ? "Обновление облачной копии не подтверждено."
    : "Состояние облачной копии неизвестно.";
  return <aside
    className={`mb-4 rounded-xl border p-3 text-sm ${warning ? "border-tone-warning/40 bg-tone-warning/5 text-ink" : "border-surface-border bg-surface text-ink-soft"}`}
    aria-label="Облачная резервная копия" role="status" data-testid="cloud-backup-status"
  >
    <p className="font-medium">{heading}</p>
    {guidance ? <p className="mt-1 text-xs text-ink-soft">{guidance}</p> : null}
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
        ? "Проверка восстановления из облака не завершена. Проверьте доступ к облаку и повторите проверку восстановления на сервере."
        : "Проверка восстановления запланирована при следующей успешной отправке."}
    </p> : null}
    {status ? <CloudStorageView usage={status.storage_usage} /> : null}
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
    else if (local.state === "unknown") causes.push("Состояние локальной копии неизвестно");
    else if (local.state === "ready" && local.reason_code === "backup_reset_pins_unknown") causes.push("Очистка копий приостановлена");
  }
  if (cloudError) {
    causes.push("Состояние облачной копии неизвестно");
  } else if (cloud) {
    if (cloud.state === "degraded") causes.push("Обновление облачной копии не подтверждено");
    else if (cloud.state === "unknown") causes.push("Состояние облачной копии неизвестно");
    if (cloud.drill_warning === "cloud_drill_failed") causes.push("Проверка восстановления не завершена");
  }
  return causes;
}

/** Routine status and scheduled maintenance belong in Settings only. */
export function BackupStatusStrip() {
  const pathname = usePathname();
  const { local, localError, cloud, cloudError, pending } = useBackupStatuses();

  // На самой странице Настроек полные карточки уже видны — строка не дублирует их.
  if (pathname?.startsWith("/settings")) return null;

  const causes = backupCauses(local, localError, cloud, cloudError);
  if (!causes.length) return null;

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
