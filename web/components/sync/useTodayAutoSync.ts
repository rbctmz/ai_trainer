"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import { fetcher, isDemo, postJSON, putJSON } from "@/lib/api";
import { syncSourceLabel } from "@/lib/sourceLabels";
import type { SyncJobResponse, TodaySyncPolicy } from "@/lib/types";

// One local admission check per page entry, not on focus or SWR revalidation.
// The server owns the actual throttle and single-flight; the ref just avoids
// redundant requests during React effect replay or a manual click.
export function useTodayAutoSync(today: boolean) {
  const { mutate } = useSWRConfig();
  const entered = useRef(false);
  const mounted = useRef(false);
  const claimed = useRef(false);
  const activeJob = useRef(false);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [policy, setPolicy] = useState<TodaySyncPolicy | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const refreshStatus = useCallback(async () => {
    if (!today || isDemo() || !mounted.current) return;
    try {
      const status = await fetcher<SyncJobResponse>("/api/sync/today");
      if (mounted.current) setPolicy(status.today_sync ?? null);
    } catch {
      // Do not turn a successful provider job into a failure of the local status read.
    }
  }, [today]);

  useEffect(() => {
    mounted.current = true;
    const cleanup = () => { mounted.current = false; };
    if (!today || isDemo() || entered.current) return cleanup;
    entered.current = true;
    if (navigator.onLine === false) {
      setMessage("Нет подключения. Показываем сохранённые данные.");
      return cleanup;
    }

    async function checkOnEntry() {
      try {
        let job = await fetcher<SyncJobResponse>("/api/sync/today");
        if (!mounted.current || claimed.current) return;
        setPolicy(job.today_sync ?? null);
        const decision = job.today_sync?.decision;
        if (decision !== "due" && decision !== "running") return;
        claimed.current = true;
        activeJob.current = true;
        setBusy(true);
        setMessage("Обновляем данные…");
        if (decision === "due") {
          job = await postJSON<SyncJobResponse>("/api/sync", { trigger: "today_open" });
          if (!mounted.current) return;
          setPolicy(job.today_sync ?? null);
          if (job.today_sync?.decision !== "running") {
            setMessage(null);
            return;
          }
        }
        const id = job.job_id;
        if (!id || job.sync_state !== "running") throw new Error("Sync job unavailable");
        for (let attempt = 0; attempt < 240; attempt += 1) {
          if (!mounted.current) return;
          const label = job.source ? ` · ${syncSourceLabel(job.source)}` : "";
          setMessage(`Обновляем данные…${label}`);
          await new Promise<void>(resolve => window.setTimeout(resolve, 2000));
          if (!mounted.current) return;
          const next = await fetcher<SyncJobResponse>("/api/sync");
          if (!mounted.current) return;
          // The manager exposes one current job. Never attribute a replacement
          // job to this attempt or start another one when its identity changes.
          if (next.job_id !== id) {
            await refreshStatus();
            void mutate(() => true);
            setMessage("Статус обновления изменился. Проверьте сохранённые данные.");
            return;
          }
          job = next;
          if (job.sync_state === "running") continue;
          if (job.sync_state === "succeeded") {
            setMessage(`Источник проверен${label}.`);
          } else if (job.sync_state === "partial") {
            setMessage(`Обновление частично завершено${label}. Можно повторить вручную.`);
          } else {
            setMessage(`Не удалось обновить данные${label}. Показываем сохранённые данные; можно повторить вручную.`);
          }
          if (job.sync_state === "succeeded" || job.sync_state === "partial") {
            void mutate(() => true);
          }
          await refreshStatus();
          return;
        }
        setMessage("Обновление ещё выполняется. Проверьте статус позже.");
      } catch {
        if (mounted.current) setMessage("Не удалось обновить данные. Показываем сохранённые данные; можно повторить вручную.");
      } finally {
        activeJob.current = false;
        if (mounted.current) setBusy(false);
      }
    }
    void checkOnEntry();
    return cleanup;
  }, [today, mutate, refreshStatus]);

  function claimManual(): boolean {
    if (activeJob.current) return false;
    // If the initial GET has not resolved, suppress that upcoming automatic start.
    claimed.current = true;
    setMessage(null);
    return true;
  }

  async function setEnabled(enabled: boolean) {
    if (!today || activeJob.current || saving) return;
    claimed.current = true;
    setSaving(true);
    setMessage(null);
    const previous = policy;
    setPolicy(current => current ? { ...current, enabled, decision: enabled ? current.decision : "disabled" } : current);
    try {
      const status = await putJSON<SyncJobResponse>("/api/sync/today", { enabled });
      if (mounted.current) setPolicy(status.today_sync ?? null);
    } catch {
      if (mounted.current) {
        setPolicy(previous);
        setMessage("Не удалось сохранить настройку автообновления.");
      }
    } finally {
      if (mounted.current) setSaving(false);
    }
  }

  return { busy, saving, message, policy, claimManual, setEnabled, refreshStatus };
}

export function todayPolicyMessage(policy: TodaySyncPolicy | null): string | null {
  switch (policy?.decision) {
    case "recent": return "Источник проверен недавно.";
    case "cooldown": return "Недавняя проверка источника; повторите вручную при необходимости.";
    case "backoff": return "Предыдущее обновление не завершилось. Можно повторить вручную.";
    case "manual_required": return "Нужна ручная синхронизация для первичной загрузки или восстановления пропусков.";
    case "unavailable": return "Не удалось проверить автообновление. Можно обновить вручную.";
    case "unconfigured": return "Источник данных не настроен.";
    default: return null;
  }
}

export function formatSourceCheck(value: string): string {
  // The backend already expressed time in the athlete timezone.
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(value);
  return match ? `${match[3]}.${match[2]} ${match[4]}:${match[5]}` : "время не определено";
}
