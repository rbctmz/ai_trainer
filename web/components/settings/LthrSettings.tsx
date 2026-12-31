"use client";

import { useEffect, useRef, useState } from "react";
import useSWR, { type KeyedMutator } from "swr";
import { LthrHistoryEstimateView } from "./LthrHistoryEstimate";
import { fetcher, postJSON, putJSON } from "@/lib/api";
import { thresholdSourceLabel } from "@/lib/thresholdLabels";
import type {
  AthleteProfileResponse, EffectiveLthrThreshold, LthrSport,
  SetLthrThresholdRequest, ThresholdValue, LthrEstimatesResponse,
} from "@/lib/types";

const sports: [LthrSport, string][] = [
  ["bike", "Велосипед"], ["run", "Бег"], ["swim", "Плавание"],
];
const statusLabel = {
  valid: "Из профиля", missing: "Нет данных", invalid: "Некорректное значение",
  ambiguous: "Неоднозначное значение", legacy: "Дисциплина не указана",
};
function display(value: ThresholdValue): string {
  if (value.value == null) return "Нет значения";
  return `${value.value} уд/мин · ${thresholdSourceLabel(value.source)}`;
}

interface EditorProps {
  sport: LthrSport;
  label: string;
  value: EffectiveLthrThreshold;
  update: (value: EffectiveLthrThreshold) => Promise<void>;
  busy: boolean;
  acquire: () => boolean;
  release: () => void;
  estimates: LthrEstimatesResponse | undefined;
  refreshEstimates: () => void;
  refreshProfile: () => void;
  revision: number;
  estimateUnavailable: boolean;
}

function SportEditor({ sport, label, value, update, busy, acquire, release, estimates, refreshEstimates, refreshProfile, revision, estimateUnavailable }: EditorProps) {
  const [draft, setDraft] = useState("");
  const [manualRevision, setManualRevision] = useState(0);
  const [pending, setPending] = useState<"save" | "reset" | null>(null);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => { setMessage(""); setFailed(false); }, [revision]);
  const valid = /^\d+$/.test(draft) && Number(draft) >= 1 && Number(draft) <= 250;
  const already = valid && value.manual_value === Number(draft);
  const id = `lthr-${sport}`;
  const importedDiffers = value.profile_value != null &&
    (value.tss.source !== "profile" || value.profile_value !== value.tss.value);
  const runFallback = value.planning_usage === "run_fallback";

  async function change(reset: boolean) {
    if ((!reset && (!valid || already)) || !acquire()) return;
    setManualRevision(current => current + 1);
    setPending(reset ? "reset" : "save");
    setMessage("");
    setFailed(false);
    try {
      const payload: SetLthrThresholdRequest = { value: Number(draft) };
      const next = reset
        ? await postJSON<EffectiveLthrThreshold>(`/api/settings/thresholds/lthr/${sport}/reset`, undefined)
        : await putJSON<EffectiveLthrThreshold>(`/api/settings/thresholds/lthr/${sport}`, payload);
      await update(next);
      refreshEstimates();
      setDraft("");
      setMessage(reset ? "Автоматический выбор восстановлен." : "Порог сохранён.");
    } catch {
      setFailed(true);
      setMessage("Не удалось сохранить изменение. Попробуйте ещё раз.");
    } finally {
      setPending(null);
      release();
    }
  }

  return (
    <fieldset className="min-w-0 rounded-xl border border-surface-border p-3">
      <legend className="px-1 text-sm font-semibold text-ink">{label}</legend>
      <div className="text-sm text-ink-soft">Для нагрузки</div>
      <div className="mt-1 text-xl font-bold tabular-nums text-ink">
        {value.tss.value == null ? "Нет значения" : `${value.tss.value} уд/мин`}
      </div>
      {value.tss.source && <div className="text-sm text-ink-soft">{thresholdSourceLabel(value.tss.source)}</div>}
      {importedDiffers && <p className="mt-1 text-sm text-ink-soft">Из профиля: {value.profile_value} уд/мин</p>}
      {value.profile_value == null && <p className="mt-1 text-sm text-ink-soft">Профиль: {statusLabel[value.profile_status]}</p>}
      <p className="mt-2 text-sm text-ink-soft">
        {runFallback
          ? value.planning.value == null
            ? "Без порогового темпа план задаёт цель по усилию."
            : "Новые планы используют этот порог, если нет порогового темпа."
          : "В планах этой дисциплины ЧСС не задаёт цель."}
      </p>
      <label htmlFor={id} className="mt-3 block text-sm font-semibold text-ink">LTHR, уд/мин</label>
      <input
        id={id} inputMode="numeric" autoComplete="off" disabled={busy} value={draft}
        onChange={event => { setDraft(event.target.value); setMessage(""); setFailed(false); }}
        aria-invalid={draft !== "" && !valid} aria-describedby={`${id}-help ${id}-preview`}
        className="mt-1 min-h-11 w-full rounded-lg border border-ink-soft/60 bg-surface px-3 py-2 text-base text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
      />
      <p id={`${id}-help`} className="mt-1 text-xs text-ink-soft">Целое число от 1 до 250.</p>
      <div id={`${id}-preview`} aria-live="polite" className="mt-2 text-sm text-ink">
        {draft && !valid && "Введите целое число от 1 до 250."}
        {already && "Это значение уже установлено вручную."}
        {valid && !already && (
          <p className="rounded-lg border-l-4 border-tone-warning bg-tone-warning/10 px-3 py-2">
            Было {display(value.tss)}. Станет {Number(draft)} уд/мин вручную.
          </p>
        )}
      </div>
      <button type="button" disabled={!valid || already || busy} onClick={() => change(false)}
        className="mt-2 min-h-11 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-foreground disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
        {pending === "save" ? "Сохраняем…" : "Сохранить LTHR"}
      </button>
      {value.manual_value != null && (
        <div className="mt-3 border-t border-surface-border pt-3 text-sm text-ink-soft">
          <p className="font-semibold text-ink">После сброса</p>
          <p>Для нагрузки — {display(value.after_reset.tss)}</p>
          {runFallback && (
            <p>{value.after_reset.planning.value == null
              ? "Без порогового темпа цель будет по усилию."
              : "Без порогового темпа этот порог задаст цель по ЧСС."}</p>
          )}
          <button type="button" disabled={busy} onClick={() => change(true)}
            className="mt-2 min-h-11 rounded-lg border border-surface-border px-3 font-semibold text-ink disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
            {pending === "reset" ? "Возвращаем…" : "Вернуть автоматический выбор"}
          </button>
        </div>
      )}
      {estimates?.[sport] && (
        <LthrHistoryEstimateView
          sport={sport} estimate={estimates[sport]}
          fromDate={estimates.from_date} toDate={estimates.to_date}
          busy={busy || estimateUnavailable} acquire={acquire} release={release}
          update={update} refresh={refreshEstimates} refreshProfile={refreshProfile}
          revision={revision} manualRevision={manualRevision}
        />
      )}
      {message && <p role={failed ? "alert" : "status"} className="mt-2 text-sm text-ink">{message}</p>}
    </fieldset>
  );
}

export function LthrSettings({ data, mutate }: {
  data: AthleteProfileResponse;
  mutate: KeyedMutator<AthleteProfileResponse>;
}) {
  const values = data.effective_thresholds?.lthr_by_sport;
  const { data: estimates, error: estimateError, isLoading: estimatesLoading, mutate: refreshEstimates } = useSWR<LthrEstimatesResponse>("/api/settings/thresholds/lthr/estimates", fetcher);
  const hasValues = Boolean(values);
  const hasEstimates = Boolean(estimates);
  useEffect(() => {
    // The late profile can move coverage below the viewport. Respect a user
    // who has since moved focus to a different setting.
    if (hasValues && window.location.hash === "#coverage" &&
      (document.activeElement?.id === "coverage-heading" || document.activeElement === document.body)) {
      document.getElementById("coverage")?.scrollIntoView();
    }
  }, [hasValues, hasEstimates]);
  const lock = useRef(false);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  function acquire() {
    if (lock.current) return false;
    lock.current = true;
    setRevision(current => current + 1);
    setBusy(true);
    return true;
  }
  function release() {
    lock.current = false;
    setBusy(false);
  }
  async function update(sport: LthrSport, value: EffectiveLthrThreshold) {
    await mutate(current => current?.effective_thresholds?.lthr_by_sport ? {
      ...current,
      effective_thresholds: {
        ...current.effective_thresholds,
        lthr_by_sport: { ...current.effective_thresholds.lthr_by_sport, [sport]: value },
      },
    } : current, { revalidate: false });
    void mutate();
  }
  if (!values) return null;
  return (
    <section aria-labelledby="lthr-heading" className="mt-5 border-t border-surface-border pt-5">
      <h3 id="lthr-heading" className="font-semibold text-ink">Порог ЧСС (LTHR)</h3>
      <p className="mt-1 text-sm text-ink-soft">
        С момента сохранения этот порог применяется для расчёта нагрузки по среднему пульсу.
        Синхронизация сохраняет ручной выбор. История и готовые планы не меняются.
        Intervals.icu рассчитывает цели по пульсу от своего порога.
      </p>
      <p className="mt-2 text-sm text-ink-soft">LTHR — приблизительная частота пульса около лактатного порога. Оценка по истории не является точным измерением.</p>
      {estimatesLoading && <p role="status">Загружаем оценки…</p>}
      {estimateError && <p role="alert">Не удалось загрузить оценки. <button type="button" className="underline" onClick={() => void refreshEstimates()}>Повторить</button></p>}
      <div className="mt-3 grid gap-3 lg:grid-cols-3">
        {sports.map(([sport, label]) => values[sport] && (
          <SportEditor key={sport} sport={sport} label={label} value={values[sport]}
            update={v => update(sport, v)} busy={busy} acquire={acquire} release={release} estimates={estimates} refreshEstimates={() => void refreshEstimates()} refreshProfile={() => void mutate()} revision={revision} estimateUnavailable={Boolean(estimateError)} />
        ))}
      </div>
    </section>
  );
}
