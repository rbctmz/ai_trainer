"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError, postJSON } from "@/lib/api";
import { thresholdSourceLabel } from "@/lib/thresholdLabels";
import type {
  ApplyLthrEstimateRequest, EffectiveLthrThreshold, LthrHistoryEstimate, LthrSport,
} from "@/lib/types";

const reasons = {
  no_history: "Нет подходящей истории тренировок.",
  no_heart_rate: "Нужны подходящие тренировки с данными среднего и максимального пульса.",
  no_continuous_effort: "Нужны непрерывные усилия подходящей длительности с данными о движении.",
  no_intensity: "Не хватает данных мощности или темпа относительно порога либо оценки усилия всей тренировки.",
  one_day: "Нужны подходящие усилия в разные дни, минимум за два дня.",
  too_old: "Последнее подходящее усилие устарело.",
  disagreement: "Результаты усилий слишком различаются.",
  already_manual: "Это значение уже установлено вручную.",
};

export function LthrHistoryEstimateView({
  sport, estimate, fromDate, toDate, busy, acquire, release, update,
  refresh, refreshProfile, revision, manualRevision,
}: {
  sport: LthrSport;
  estimate: LthrHistoryEstimate;
  fromDate: string;
  toDate: string;
  busy: boolean;
  acquire: () => boolean;
  release: () => void;
  update: (result: EffectiveLthrThreshold) => Promise<void>;
  refresh: () => void;
  refreshProfile: () => void;
  revision: number;
  manualRevision: number;
}) {
  const [preview, setPreview] = useState<LthrHistoryEstimate | null>(null);
  const [message, setMessage] = useState("");
  const previewRef = useRef<HTMLDivElement>(null);
  const applyRef = useRef<HTMLButtonElement>(null);
  const focusTransition = useRef<"open" | "cancel" | null>(null);
  useLayoutEffect(() => {
    if (focusTransition.current === "open" && preview) {
      previewRef.current?.focus();
      focusTransition.current = null;
    } else if (focusTransition.current === "cancel" && !preview) {
      applyRef.current?.focus();
      focusTransition.current = null;
    }
  }, [preview]);
  useEffect(() => { setPreview(null); }, [manualRevision]);
  useEffect(() => { setMessage(""); }, [revision]);
  async function apply() {
    if (!preview?.token || !acquire()) return;
    try {
      const result = await postJSON<EffectiveLthrThreshold>(
        `/api/settings/thresholds/lthr/${sport}/apply-estimate`,
        { token: preview.token } satisfies ApplyLthrEstimateRequest,
      );
      await update(result);
      setPreview(null);
      setMessage("Оценка закреплена вручную.");
      refresh();
    } catch (error) {
      setPreview(null);
      setMessage(error instanceof ApiError && error.status === 409
        ? "Данные изменились. Проверьте обновлённую оценку и подтвердите заново."
        : "Не удалось применить оценку. Обновите данные и попробуйте снова.");
      refresh();
      refreshProfile();
    } finally {
      release();
    }
  }
  const sportLabel = { bike: "велосипеда", run: "бега", swim: "плавания" }[sport];
  const date = (raw: string) => {
    const parts = raw.split("-");
    return parts.length === 3 ? `${parts[2]}.${parts[1]}.${parts[0]}` : raw;
  };
  const number = (value: number) => new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(value);
  return (
    <div className="mt-4 border-t border-surface-border pt-3 text-sm text-ink">
      <h4 className="font-semibold">Оценка по истории</h4>
      {estimate.status === "available" && estimate.value != null ? (
        <>
          <p className="mt-2 text-xl font-bold tabular-nums">{estimate.value} уд/мин</p>
          <p className="text-ink-soft">
            {estimate.quality === "consistent" ? "Согласованные наблюдения" : "Ограниченные данные"}
          </p>
        </>
      ) : <p className="mt-2">{estimate.reason ? reasons[estimate.reason] : "Оценка недоступна."}</p>}
      {estimate.spread_bpm != null && (
        <p className="text-ink-soft">Размах — {number(estimate.spread_bpm)} уд/мин</p>
      )}
      {estimate.reason === "already_manual" && <p>{reasons.already_manual}</p>}
      <p className="mt-1 text-ink-soft">{date(fromDate)} — {date(toDate)} · просмотрено тренировок — {estimate.activity_count}</p>
      <p className="text-ink-soft">Отобрано наблюдений — {estimate.evidence.length}</p>
      <details className="mt-2 text-ink-soft">
        <summary className="cursor-pointer font-medium text-ink">Основания и ограничения</summary>
        <p>
          Оценка основана на медиане средней ЧСС за 2–5 разных дней.
          Последнее усилие должно быть за 30 дней, размах не более 6 уд/мин.
        </p>
        <p className="mt-2">
          {sport === "swim"
            ? "Для плавания нужны 30–60 минут или около километра за 10–30 минут. Интенсивность подтверждается скоростью плавания."
            : sport === "bike"
              ? "Для велосипеда нужны 45–60 минут либо соседние отрезки 10 и 20 минут. Интенсивность подтверждается мощностью."
              : "Для бега нужны 45–60 минут либо соседние отрезки 10 и 20 минут. Интенсивность подтверждается скоростью бега."}
          {" "}Для всей тренировки может использоваться субъективная оценка усилия.
        </p>
        <p className="mt-2">
          Сводные данные не раскрывают каждую паузу и качество каждого измерения.
          Условия и погрешность датчика влияют на результат.
          {sport === "swim" && " Измерение пульса в воде особенно ограничено."}
        </p>
        <ul className="mt-3 space-y-2 border-t border-surface-border pt-2">
          {estimate.evidence.map((item, index) => {
            let source = "Тренировка";
            if (item.source === "garmin_lap" || item.source === "intervals_lap") source = "Круг";
            if (item.source === "garmin_test") source = "Отрезки 10 и 20 минут, пульс последних 20 минут";
            const basis = {
              power: "% от FTP", pace: "% пороговой скорости бега",
              css: "% пороговой скорости плавания", rpe: "из 10 по оценке усилия",
            }[item.basis];
            return (
              <li className="rounded-lg bg-surface-muted p-2" key={`${item.date}-${index}`}>
                {date(item.date)} · {source} · {number(item.minutes)} мин · {number(item.avg_hr)} уд/мин · {number(item.intensity)} {basis}
              </li>
            );
          })}
        </ul>
      </details>
      {estimate.status === "available" && estimate.token && !preview && (
        <button ref={applyRef} type="button" disabled={busy}
          onClick={() => {
            focusTransition.current = "open";
            setPreview({ ...estimate });
            setMessage("");
          }}
          className="mt-2 min-h-11 rounded-lg border border-surface-border px-3 font-semibold disabled:opacity-60">
          Применить оценку
        </button>
      )}
      {preview && <div ref={previewRef} tabIndex={-1} className="mt-2 rounded-lg border border-tone-warning/30 bg-tone-warning/10 p-3">
        <p>
          Для {sportLabel}. Было — {preview.current.value == null ? "нет значения" : `${preview.current.value} уд/мин · ${thresholdSourceLabel(preview.current.source)}`}.
          Станет — {preview.value} уд/мин вручную.
        </p>
        <p>После подтверждения это будет ручное значение до сброса. История и готовые планы не изменятся.</p>
        <button type="button" disabled={busy} onClick={apply}
          className="mt-2 min-h-11 rounded-lg bg-accent px-3 font-semibold text-accent-foreground disabled:opacity-60">
          Подтвердить оценку
        </button>{" "}
        <button type="button" disabled={busy}
          onClick={() => { focusTransition.current = "cancel"; setPreview(null); }}
          className="min-h-11 px-3 underline">
          Отмена
        </button>
      </div>}
      {message && <p role="status" className="mt-2">{message}</p>}
    </div>
  );
}
