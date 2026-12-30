"use client";

import { useState } from "react";
import { ApiError, postJSON } from "@/lib/api";
import { thresholdSourceLabel } from "@/lib/thresholdLabels";
import type { EffectiveLthrThreshold, LthrHistoryEstimate, LthrSport } from "@/lib/types";

const reasons = {
  no_history: "Нет подходящей истории тренировок.",
  no_heart_rate: "Недостаточно данных о пульсе.",
  no_continuous_effort: "Не найдено подходящее непрерывное усилие.",
  no_intensity: "Не удалось подтвердить интенсивность усилия.",
  one_day: "Нужны подходящие усилия в разные дни.",
  too_old: "Последнее подходящее усилие устарело.",
  disagreement: "Результаты усилий слишком различаются.",
  already_manual: "Это значение уже установлено вручную.",
};

export function LthrHistoryEstimateView({ sport, estimate, period, busy, acquire, release, update, refresh }: {
  sport: LthrSport;
  estimate: LthrHistoryEstimate;
  period: string;
  busy: boolean;
  acquire: () => boolean;
  release: () => void;
  update: (result: EffectiveLthrThreshold) => Promise<void>;
  refresh: () => void;
}) {
  const [preview, setPreview] = useState<LthrHistoryEstimate | null>(null);
  const [message, setMessage] = useState("");
  async function apply() {
    if (!preview?.token || !acquire()) return;
    try {
      const result = await postJSON<EffectiveLthrThreshold>(
        `/api/settings/thresholds/lthr/${sport}/apply-estimate`, { token: preview.token },
      );
      await update(result);
      setPreview(null);
      setMessage("Оценка закреплена вручную.");
      refresh();
    } catch (error) {
      setPreview(null);
      setMessage(error instanceof ApiError && error.status === 409
        ? "Данные изменились. Оценка обновляется; проверьте её и подтвердите заново."
        : "Не удалось применить оценку. Обновите данные и попробуйте снова.");
      refresh();
    } finally {
      release();
    }
  }
  return (
    <div className="mt-4 border-t border-surface-border pt-3 text-sm text-ink">
      <h4 className="font-semibold">Оценка по истории</h4>
      <p className="mt-1 text-ink-soft">{period} · просмотрено тренировок: {estimate.activity_count}</p>
      {estimate.status === "available" && estimate.value != null
        ? <p className="mt-1 font-semibold">{estimate.value} уд/мин · {estimate.quality === "consistent" ? "согласованные наблюдения" : "ограниченные данные"}</p>
        : <p className="mt-1">{estimate.reason ? reasons[estimate.reason] : "Оценка недоступна."}</p>}
      {estimate.reason === "already_manual" && <p>{reasons.already_manual}</p>}
      {estimate.spread_bpm != null && <p className="text-ink-soft">Размах: {estimate.spread_bpm} уд/мин</p>}
      <details className="mt-2 text-ink-soft">
        <summary className="cursor-pointer font-medium text-ink">Основания и ограничения</summary>
        <p>Оценка приблизительна: условия и погрешность датчика могут повлиять на результат. {sport === "swim" && "Измерение пульса в воде особенно ограничено."}</p>
        <ul className="mt-1 list-inside list-disc">
          {estimate.evidence.map((item, index) => <li key={`${item.date}-${index}`}>{item.date}: {item.minutes} мин, {item.avg_hr} уд/мин · {item.basis} {item.intensity}{item.basis === "rpe" ? "/10" : "%"}</li>)}
        </ul>
      </details>
      {estimate.status === "available" && estimate.token && !preview && (
        <button type="button" disabled={busy} onClick={() => { setPreview({ ...estimate }); setMessage(""); }} className="mt-2 min-h-11 rounded-lg border border-surface-border px-3 font-semibold disabled:opacity-60">Применить оценку</button>
      )}
      {preview && <div className="mt-2 rounded-lg border border-tone-warning/30 bg-tone-warning/10 p-3">
        <p>Было: {preview.current.value == null ? "нет значения" : `${preview.current.value} уд/мин · ${thresholdSourceLabel(preview.current.source)}`}. Станет: {preview.value} уд/мин вручную.</p>
        <p>Подтверждение закрепит ручной приоритет. История и готовые планы не изменятся.</p>
        <button type="button" disabled={busy} onClick={apply} className="mt-2 min-h-11 rounded-lg bg-accent px-3 font-semibold text-accent-foreground disabled:opacity-60">Подтвердить оценку</button>{" "}
        <button type="button" disabled={busy} onClick={() => setPreview(null)} className="min-h-11 px-3 underline">Отмена</button>
      </div>}
      {message && <p role="status" className="mt-2">{message}</p>}
    </div>
  );
}
