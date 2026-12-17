"use client";

import { useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { fetcher, postJSON, putJSON } from "@/lib/api";
import { thresholdSourceLabel } from "@/lib/thresholdLabels";
import type { AthleteProfileResponse, EffectiveFtpThreshold, ThresholdValue } from "@/lib/types";

const path = "/api/settings/thresholds/ftp";
const describe = (item: ThresholdValue) => `${item.value == null ? "нет цели" : `${item.value} Вт`} · ${thresholdSourceLabel(item.source)}`;

export function ThresholdsSection() {
  const { data, error, mutate } = useSWR<AthleteProfileResponse>("/api/athlete-profile", fetcher);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const [message, setMessage] = useState("");
  const ftp = data?.effective_thresholds?.ftp;
  useEffect(() => { if (window.location.hash === "#thresholds") document.getElementById("thresholds-heading")?.focus(); }, []);
  const valid = /^\d+$/.test(draft) && Number(draft) >= 1 && Number(draft) <= 1000;
  async function change(reset: boolean) {
    if (lock.current || (!reset && !valid)) return;
    lock.current = true;
    setBusy(true);
    setMessage("");
    try {
      const result = reset ? await postJSON<EffectiveFtpThreshold>(`${path}/reset`, undefined)
        : await putJSON<EffectiveFtpThreshold>(path, { value: Number(draft) });
      await mutate(current => current ? { ...current, effective_thresholds: { ...current.effective_thresholds, ftp: result } } : current, { revalidate: false });
      setDraft("");
      setMessage(reset ? "Автоматический выбор восстановлен." : "FTP сохранён.");
    } catch {
      setMessage("Не удалось сохранить изменение. Попробуйте ещё раз.");
    } finally { lock.current = false; setBusy(false); }
  }
  return <section id="thresholds" aria-labelledby="thresholds-heading" className="scroll-mt-24">
    <h2 id="thresholds-heading" tabIndex={-1} className="text-base font-semibold text-ink">Тренировки и пороги</h2>
    <div className="mt-3 rounded-card border border-surface-border bg-surface p-4 shadow-card space-y-3">
      {error ? <p role="alert" className="text-tone-warning">Не удалось загрузить пороги. <button type="button" onClick={() => mutate()} className="underline">Повторить</button></p> : !ftp ? <p role="status">Загружаем пороги…</p> : <>
        <p className="text-sm text-ink-soft">Локальная нагрузка: {describe(ftp.tss)}<br />Новые планы: {describe(ftp.planning)}<br />Импортированный FTP: {ftp.profile_value == null ? "нет данных" : `${ftp.profile_value} Вт`}</p>
        <label htmlFor="ftp-value" className="block text-sm font-semibold text-ink">FTP, Вт</label>
        <input id="ftp-value" inputMode="numeric" value={draft} disabled={busy} onChange={event => { setDraft(event.target.value); setMessage(""); }} aria-invalid={draft !== "" && !valid} aria-describedby="ftp-help" className="w-full max-w-48 rounded-lg border border-surface-border bg-surface px-3 py-2 text-ink" />
        <p id="ftp-help" className="text-sm text-ink-soft">Целое число от 1 до 1000 Вт.</p>
        {valid && <p className="text-sm text-ink-soft">Было: нагрузка {describe(ftp.tss)}; планы {describe(ftp.planning)}. Станет: {draft} Вт вручную для локальной нагрузки и новых планов.</p>}
        <button type="button" disabled={!valid || busy} onClick={() => change(false)} className="rounded-lg bg-accent px-4 py-2 font-semibold text-accent-foreground disabled:opacity-50">Сохранить FTP</button>
        {ftp.manual_value != null && <p className="text-sm text-ink-soft">После сброса: нагрузка {describe(ftp.after_reset.tss)}; новые планы {describe(ftp.after_reset.planning)}.</p>}
        <button type="button" disabled={busy || ftp.manual_value == null} onClick={() => change(true)} className="rounded-lg border border-surface-border px-4 py-2 text-ink disabled:opacity-50">Вернуть автоматический выбор</button>
        {message && <p role="status" className="text-sm text-ink-soft">{message}</p>}
      </>}
    </div>
  </section>;
}
