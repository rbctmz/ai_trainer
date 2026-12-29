"use client";

import { useEffect, useRef, useState } from "react";
import useSWR from "swr";
import { fetcher, postJSON, putJSON } from "@/lib/api";
import { thresholdSourceLabel } from "@/lib/thresholdLabels";
import type { AthleteProfileResponse, EffectiveLthrThreshold, LthrSport, SetLthrThresholdRequest, ThresholdValue } from "@/lib/types";

type Sport = LthrSport;
const sports: [Sport, string][] = [["bike", "Велосипед"], ["run", "Бег"], ["swim", "Плавание"]];
const display = (v: ThresholdValue) => v.value == null ? "Нет значения" : `${v.value} уд/мин · ${thresholdSourceLabel(v.source)}`;
const statusLabel = { valid: "Из профиля", missing: "Нет данных", invalid: "Некорректное значение", ambiguous: "Неоднозначное значение", legacy: "Дисциплина не указана" };

function SportEditor({ sport, label, value, update, busy, acquire, release }: { sport: Sport; label: string; value: EffectiveLthrThreshold; update: (value: EffectiveLthrThreshold) => Promise<void>; busy: boolean; acquire: () => boolean; release: () => void }) {
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<"save" | "reset" | null>(null);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  const lock = useRef(false);
  const valid = /^\d+$/.test(draft) && Number(draft) >= 1 && Number(draft) <= 250;
  const already = valid && value.manual_value === Number(draft);
  async function change(reset: boolean) {
    if (lock.current || (!reset && (!valid || already)) || !acquire()) return;
    lock.current = true;
    setPending(reset ? "reset" : "save");
    setMessage("");
    setFailed(false);
    try {
      const payload: SetLthrThresholdRequest = { value: Number(draft) };
      const next = reset
        ? await postJSON<EffectiveLthrThreshold>(`/api/settings/thresholds/lthr/${sport}/reset`, undefined)
        : await putJSON<EffectiveLthrThreshold>(`/api/settings/thresholds/lthr/${sport}`, payload);
      await update(next);
      setDraft("");
      setMessage(reset ? "Автоматический выбор восстановлен." : "Порог сохранён.");
    } catch {
      setFailed(true);
      setMessage("Не удалось сохранить изменение. Попробуйте ещё раз.");
    } finally {
      lock.current = false;
      setPending(null);
      release();
    }
  }
  const id = `lthr-${sport}`;
  return <fieldset className="min-w-0 rounded-xl border border-surface-border p-3">
    <legend className="px-1 text-sm font-semibold text-ink">{label}</legend>
    <dl className="space-y-1 text-sm text-ink-soft">
      <div><dt className="inline">Нагрузка: </dt><dd className="inline font-medium text-ink">{display(value.tss)}</dd></div>
      <div><dt className="inline">Доступно для планов: </dt><dd className="inline font-medium text-ink">{display(value.planning)}</dd></div>
      <div><dt className="inline">Из профиля: </dt><dd className="inline">{value.profile_value == null ? statusLabel[value.profile_status] : `${value.profile_value} уд/мин`}</dd></div>
    </dl>
    <p className="mt-2 text-sm text-ink-soft">{value.planning_usage === "run_fallback" ? "В беговом плане используется, если нет порогового темпа." : "Текущие шаблоны этой дисциплины не используют порог ЧСС для цели."}</p>
    <label htmlFor={id} className="mt-3 block text-sm font-semibold text-ink">LTHR, уд/мин</label>
    <input id={id} inputMode="numeric" autoComplete="off" disabled={busy} value={draft} onChange={event => { setDraft(event.target.value); setMessage(""); setFailed(false); }} aria-invalid={draft !== "" && !valid} aria-describedby={`${id}-help ${id}-preview`} className="mt-1 min-h-11 w-full rounded-lg border border-ink-soft/60 bg-surface px-3 py-2 text-base text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent" />
    <p id={`${id}-help`} className="mt-1 text-xs text-ink-soft">Целое число от 1 до 250.</p>
    <div id={`${id}-preview`} aria-live="polite" className="mt-2 text-sm text-ink">
      {draft && !valid && "Введите целое число от 1 до 250."}
      {already && "Это значение уже установлено вручную."}
      {valid && !already && <p className="rounded-lg border-l-4 border-tone-warning bg-tone-warning/10 px-3 py-2">Было: {display(value.tss)}. Станет: {draft} уд/мин вручную. Локальная нагрузка по среднему пульсу учитывает порог с момента установки. {value.planning_usage === "run_fallback" && "Новые беговые планы используют его при отсутствии порогового темпа. "}История и готовые планы не изменятся.</p>}
    </div>
    <button type="button" disabled={!valid || already || busy} onClick={() => change(false)} className="mt-2 min-h-11 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-foreground disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">{pending === "save" ? "Сохраняем…" : "Сохранить LTHR"}</button>
    {value.manual_value != null && <div className="mt-3 border-t border-surface-border pt-3 text-sm text-ink-soft"><p className="font-semibold text-ink">После сброса</p><p>Нагрузка: {display(value.after_reset.tss)}</p><p>Для планов: {display(value.after_reset.planning)}</p><button type="button" disabled={busy} onClick={() => change(true)} className="mt-2 min-h-11 rounded-lg border border-surface-border px-3 font-semibold text-ink disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">{pending === "reset" ? "Возвращаем…" : "Вернуть автоматический выбор"}</button></div>}
    {message && <p role={failed ? "alert" : "status"} className="mt-2 text-sm text-ink">{message}</p>}
  </fieldset>;
}

export function LthrSettings() {
  const { data, error, isLoading, mutate } = useSWR<AthleteProfileResponse>("/api/athlete-profile", fetcher);
  const values = data?.effective_thresholds?.lthr_by_sport;
  const hasValues = Boolean(values);
  useEffect(() => {
    if (hasValues && window.location.hash === "#coverage") document.getElementById("coverage")?.scrollIntoView();
  }, [hasValues]);
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  function acquire() {
    if (lock.current) return false;
    lock.current = true;
    setBusy(true);
    return true;
  }
  function release() {
    lock.current = false;
    setBusy(false);
  }
  async function update(sport: Sport, value: EffectiveLthrThreshold) {
    await mutate(current => current?.effective_thresholds?.lthr_by_sport ? { ...current, effective_thresholds: { ...current.effective_thresholds, lthr_by_sport: { ...current.effective_thresholds.lthr_by_sport, [sport]: value } } } : current, { revalidate: false });
    void mutate();
  }
  return <section aria-labelledby="lthr-heading" className="mt-5 border-t border-surface-border pt-5">
    <h3 id="lthr-heading" className="font-semibold text-ink">Порог ЧСС (LTHR)</h3>
    <p className="mt-1 text-sm text-ink-soft">Изменение действует здесь. В Intervals.icu цели по пульсу рассчитываются от порога в самом сервисе.</p>
    {isLoading && !data && <p role="status" className="mt-3 text-sm text-ink-soft">Загружаем пороги ЧСС…</p>}
    {error && <p role="alert" className="mt-3 text-sm text-ink">Не удалось загрузить пороги. <button type="button" className="underline" onClick={() => void mutate()}>Повторить</button></p>}
    {values && (
      <div className="mt-3 grid gap-3 lg:grid-cols-3">
        {sports.map(([sport, label]) => values[sport] && (
          <SportEditor key={sport} sport={sport} label={label} value={values[sport]}
            update={v => update(sport, v)} busy={busy} acquire={acquire} release={release} />
        ))}
      </div>
    )}
  </section>;
}
