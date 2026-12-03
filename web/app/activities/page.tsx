"use client";

import { Fragment, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { ApiError, deleteJSON, fetcher, postJSON, putJSON } from "@/lib/api";
import {
  Activity,
  ActivityInterval,
  ActivitiesResponse,
  ActivityIntervals,
  ActivityPowerCurve,
  AthleteProfileResponse,
  PlanVsFact,
  PlanVsFactMatch,
  PlanVsFactStep,
  SwimSeriesFactResponse,
} from "@/lib/types";
import { DrillDownHeader } from "@/components/ui/DrillDownHeader";
import { StripBar, StripSegment } from "@/components/WorkoutStrip";
import { SessionProjectionSummary } from "@/components/session/SessionProjectionSummary";
import { SwimSeriesComparison } from "@/components/swim/SwimSeriesComparison";

const TSS_SOURCE_LABELS: Record<string, string> = {
  power: "по мощности",
  pace: "по темпу",
  heart_rate: "по пульсу",
  heuristic: "оценочно",
  stages: "по этапам",
};

const STRUCTURE_SOURCE_LABELS: Record<string, string> = {
  garmin: "Круги Garmin",
  intervals: "Интервалы Intervals.icu",
};

const INTENSITY_TYPE_LABELS: Record<string, string> = {
  warmup: "разминка",
  active: "работа",
  interval: "интервал",
  recovery: "восстановление",
  cooldown: "заминка",
};

const PLAN_STEP_NAME_LABELS: Record<string, string> = {
  "Warm-up": "Разминка",
  "Aerobic endurance": "Аэробная работа",
  "Steady finish": "Ускорение в конце",
  "Cool-down": "Заминка",
};

function formatCssPace(secondsPer100m: number): string {
  const rounded = Math.round(secondsPer100m);
  return `${Math.floor(rounded / 60)}:${String(rounded % 60).padStart(2, "0")}/100м`;
}

function formatIntervalTime(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function formatIntervalDistance(
  { distance_km: distanceKm, distance_meters: distanceMeters }: ActivityInterval,
  isSwim: boolean,
): string | null {
  if (isSwim && distanceMeters != null) return `${distanceMeters} м`;
  if (distanceKm == null) return null;
  if (isSwim) return `≈${Math.round(distanceKm * 1000)} м`;
  if (distanceKm >= 1) {
    const rounded = Math.round(distanceKm * 10) / 10;
    return `${rounded} км`;
  }
  return `${Math.round(distanceKm * 1000)} м`;
}

function ActivityIntervalList({ items, isSwim }: { items: ActivityInterval[]; isSwim: boolean }) {
  return (
    <ul className="mt-2 space-y-1.5 text-sm text-ink">
      {items.map((iv, index) => {
        const distance = formatIntervalDistance(iv, isSwim);
        return (
          <li
            key={index}
            className="flex flex-wrap items-center gap-x-2 gap-y-1"
          >
            <span className="rounded border border-surface-border bg-surface px-1.5 py-0.5 text-xs font-semibold text-ink-soft">
              #{index + 1}
            </span>
            {iv.intensity_type ? (
              <span className="text-xs text-ink-faint">
                {INTENSITY_TYPE_LABELS[iv.intensity_type] ?? iv.intensity_type}
              </span>
            ) : null}
            {iv.moving_time != null ? (
              <span className="font-medium tabular-nums">
                {formatIntervalTime(iv.moving_time)}
              </span>
            ) : null}
            {distance != null ? (
              <span className="text-ink-soft">{distance}</span>
            ) : null}
            {iv.average_watts != null ? (
              <span className="text-ink-soft">{iv.average_watts} Вт</span>
            ) : null}
            {iv.average_heartrate != null ? (
              <span className="text-ink-soft">пульс {iv.average_heartrate}</span>
            ) : null}
            {iv.zone != null ? (
              <span className="text-ink-soft">зона {iv.zone}</span>
            ) : null}
            {iv.training_load != null ? (
              <span className="text-ink-faint">нагрузка {iv.training_load}</span>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function formatPlanDelta(delta: number): string {
  const pct = Math.round(delta * 100);
  return `${pct > 0 ? "+" : ""}${pct}%`;
}

function planStepLabel(step: PlanVsFactStep, index: number): string {
  const name = String(step.name || "").trim();
  if (PLAN_STEP_NAME_LABELS[name]) return PLAN_STEP_NAME_LABELS[name];
  const kind = String(step.segment_kind || "").toLowerCase();
  if (kind === "warmup") return "Разминка";
  if (kind === "cooldown") return "Заминка";
  if (kind === "recovery") return "Восстановление";
  if (String(step.type || "").toLowerCase() === "work") {
    return `Рабочий этап ${index + 1}`;
  }
  return `Этап ${index + 1}`;
}

function formatPlannedTarget(step: PlanVsFactStep): string | null {
  const target = step.target_zone;
  if (typeof target === "number" && Number.isFinite(target)) {
    return `${Math.round(target * 100)}% порога`;
  }
  if (!target || typeof target !== "object") return null;
  const typeLabels: Record<string, string> = {
    pace: "темп",
    power: "мощность",
    heart_rate: "пульс",
    relative_rpe: "субъективная нагрузка",
  };
  const type = String(target.type || "");
  const metric = typeLabels[type] ?? "интенсивность";
  if (target.relative_low != null && target.relative_high != null) {
    return `${metric} ${Math.round(target.relative_low * 100)}–${Math.round(
      target.relative_high * 100,
    )}% порога`;
  }
  if (target.low != null && target.high != null) {
    return `${metric} ${target.low}–${target.high}`;
  }
  return metric;
}

function formatActualPartCount(count: number): string {
  const mod100 = count % 100;
  const mod10 = count % 10;
  const word =
    mod100 >= 11 && mod100 <= 14
      ? "участков"
      : mod10 === 1
        ? "участок"
        : mod10 >= 2 && mod10 <= 4
          ? "участка"
          : "участков";
  return `${count} ${word}`;
}

function plannedStripSegments(
  planned: PlanVsFactStep[] | null | undefined,
): StripSegment[] {
  if (!planned?.length) return [];
  const segments: StripSegment[] = [];
  planned.forEach((step, index) => {
    const seconds = Math.max(0, Number(step.duration_seconds) || 0);
    if (seconds <= 0) return;
    const type = String(step.type || "").toLowerCase();
    const kind = String(step.segment_kind || "").toLowerCase();
    const zone = plannedZone(step);
    let tone = "bg-ink-faint/20";
    let heightPct = zone != null ? clampStripHeight(zone * 100) : 38;
    if (kind === "warmup" || kind === "cooldown") {
      tone = "bg-ink-faint/25";
    } else if (type === "rest" || kind === "recovery") {
      tone = "bg-tone-success/30";
    } else if (type === "work") {
      tone = "bg-tone-danger/40";
      if (zone == null) heightPct = 90;
    }
    const label = planStepLabel(step, index);
    segments.push({
      seconds,
      label,
      title: `${label} · ${formatIntervalTime(seconds)}${
        zone != null ? ` · ${Math.round(zone * 100)}%` : ""
      }`,
      tone,
      heightPct,
    });
  });
  return segments;
}

function plannedZone(step: PlanVsFactStep): number | null {
  const raw = step.target_zone as unknown;
  if (typeof raw === "number" && Number.isFinite(raw)) return raw;
  if (raw && typeof raw === "object") {
    const relative = (raw as { relative_high?: unknown }).relative_high;
    if (typeof relative === "number" && Number.isFinite(relative)) return relative;
  }
  return null;
}

function factStripSegments(intervals: ActivityInterval[]): StripSegment[] {
  const segments: StripSegment[] = [];
  let cursor = 0;
  intervals.forEach((iv, index) => {
    const start = Math.max(0, Number(iv.start_index) || 0);
    const seconds = Math.max(
      0,
      Number(iv.moving_time ?? iv.elapsed_time) || 0,
    );
    // start_index — смещение в секундах на таймлайне (1s-сэмплы IC); если между
    // интервалами есть разрыв (например, разминка/пауза не входят в детект),
    // вставляем нейтральный gap, чтобы факт выравнивался с планом (review P2).
    if (start > cursor) {
      const gapSeconds = start - cursor;
      segments.push({
        seconds: gapSeconds,
        label: "",
        title: `Пауза ${formatIntervalTime(gapSeconds)}`,
        tone: "bg-ink-faint/10",
        heightPct: 12,
      });
    }
    if (seconds <= 0) {
      cursor = Math.max(cursor, start);
      return;
    }
    const zone = Number(iv.zone) || 0;
    let tone = "bg-ink-faint/20";
    let heightPct = 35;
    if (zone >= 4) {
      tone = "bg-tone-danger/40";
      heightPct = 90;
    } else if (zone === 3) {
      tone = "bg-tone-warning/40";
      heightPct = 75;
    } else if (zone >= 1) {
      tone = "bg-tone-success/30";
      heightPct = 55;
    }
    segments.push({
      seconds,
      label: `${Math.round(seconds / 60)}′`,
      title: `Интервал ${index + 1} · ${formatIntervalTime(seconds)}${
        zone ? ` · зона ${zone}` : ""
      }${iv.average_heartrate ? ` · пульс ${iv.average_heartrate}` : ""}`,
      tone,
      heightPct,
    });
    cursor = start + seconds;
  });
  return segments;
}

function intensityTone(match: PlanVsFactMatch): string {
  const intensity = match.intensity;
  if (!intensity || intensity.status === "unavailable") return "bg-ink-faint/25";
  if (intensity.status === "within") return "bg-tone-success/45";
  const actual = intensity.actual_relative;
  const boundary =
    intensity.status === "below" ? intensity.target_low : intensity.target_high;
  if (actual != null && boundary != null && Math.abs(actual - boundary) <= 0.1) {
    return "bg-tone-warning/50";
  }
  return "bg-tone-danger/50";
}

function sourceDivisions(
  interval: ActivityInterval,
  includeStageStart: boolean,
): number[] {
  const durations = interval.source_interval_durations ?? [];
  const total = durations.reduce((sum, duration) => sum + duration, 0);
  if (total <= 0) return includeStageStart ? [0] : [];
  let cursor = 0;
  const internal = durations.slice(0, -1).map((duration) => {
    cursor += duration;
    return Math.round((cursor / total) * 1000) / 10;
  });
  return includeStageStart ? [0, ...internal] : internal;
}

function matchedFactStripSegments(matches: PlanVsFactMatch[]): StripSegment[] {
  return matches.flatMap((match, index) => {
    const actual = match.actual;
    const seconds = Math.max(
      0,
      Number(actual?.moving_time ?? actual?.elapsed_time) || 0,
    );
    if (!actual || seconds <= 0) return [];
    const relative = match.intensity?.actual_relative;
    const label =
      relative != null
        ? `${Math.round(relative * 100)}%`
        : planStepLabel(match.planned, index);
    const pulse = match.intensity?.average_heartrate;
    return [
      {
        seconds,
        label,
        title: `${planStepLabel(match.planned, index)} · ${formatIntervalTime(
          seconds,
        )}${relative != null ? ` · ${Math.round(relative * 100)}% порога` : ""}${
          pulse != null ? ` · пульс ${pulse}` : ""
        }`,
        tone: intensityTone(match),
        heightPct: relative != null ? clampStripHeight(relative * 100) : 35,
        divisionsPct: sourceDivisions(actual, index > 0),
      },
    ];
  });
}

function formatActualIntensity(match: PlanVsFactMatch): string | null {
  const intensity = match.intensity;
  if (!intensity || intensity.actual_value == null) return null;
  const relative =
    intensity.actual_relative != null
      ? ` · ${Math.round(intensity.actual_relative * 100)}% порога`
      : "";
  if (intensity.unit === "seconds_per_km") {
    return `темп ${formatIntervalTime(intensity.actual_value)}/км${relative}`;
  }
  if (intensity.unit === "seconds_per_100m") {
    return `темп ${formatIntervalTime(intensity.actual_value)}/100м${relative}`;
  }
  if (intensity.unit === "watts") {
    return `мощность ${Math.round(intensity.actual_value)} Вт${relative}`;
  }
  if (intensity.unit === "bpm") {
    return `пульс ${Math.round(intensity.actual_value)} уд/мин${relative}`;
  }
  return null;
}

function intensityStatusLabel(match: PlanVsFactMatch): string | null {
  const status = match.intensity?.status;
  if (!status || status === "unavailable") return null;
  if (status === "within") return "интенсивность в цели";
  if (status === "below") return "интенсивность ниже цели";
  return "интенсивность выше цели";
}

function clampStripHeight(value: number): number {
  return Math.max(28, Math.min(100, Math.round(value)));
}

function tssProvenanceLabel(activity: Activity): string | null {
  const sourceLabel = activity.tss_source ? TSS_SOURCE_LABELS[activity.tss_source] : null;
  if (!sourceLabel) return null;
  if (activity.tss_source === "power" && activity.tss_ftp_used != null) {
    return `${sourceLabel}, FTP ${Math.round(activity.tss_ftp_used)}`;
  }
  if (activity.tss_source === "pace" && activity.tss_pace_used != null) {
    return `${sourceLabel}, CSS ${formatCssPace(activity.tss_pace_used)}`;
  }
  return sourceLabel;
}

function ftpDriftHint(
  activity: Activity,
  profileFtp: number | null | undefined,
): string | null {
  if (
    activity.tss_source !== "power" ||
    activity.tss_ftp_used == null ||
    activity.tss_ftp_used <= 0 ||
    profileFtp == null ||
    profileFtp <= 0
  ) {
    return null;
  }
  const used = activity.tss_ftp_used;
  const base = Math.min(used, profileFtp);
  const pct = (Math.abs(profileFtp - used) / base) * 100;
  if (pct < 10) {
    return null;
  }
  return `FTP профиля сейчас ${Math.round(profileFtp)} Вт, эта активность посчитана по ${Math.round(used)} Вт`;
}

export default function ActivitiesPage() {
  const { data, error, isLoading, mutate } = useSWR<ActivitiesResponse>(
    "/api/activities?days=30",
    fetcher,
  );
  const { data: profileData } = useSWR<AthleteProfileResponse>(
    "/api/athlete-profile",
    fetcher,
  );
  const [selected, setSelected] = useState<Activity | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const pageContent = useRef<HTMLElement | null>(null);

  function openActivity(activity: Activity, trigger: HTMLElement) {
    opener.current = trigger;
    setSelected(activity);
  }

  const closeActivity = useCallback(() => {
    setSelected(null);
    opener.current?.focus();
    opener.current = null;
  }, []);
  const focusPage = useCallback(() => pageContent.current?.focus(), []);

  return (
    <main ref={pageContent} tabIndex={-1} className="space-y-5">
      <DrillDownHeader title="Активности" />

      {isLoading ? <div className="h-40 animate-pulse rounded-card bg-surface" /> : null}
      {error ? (
        <div className="rounded-card border border-tone-danger/30 bg-tone-danger/10 p-4 text-sm text-tone-danger">
          Не удалось загрузить активности. Проверьте, что ./run_web.sh запущен.
        </div>
      ) : null}

      {data?.has_data ? (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Total label="Тренировок" value={`${data.totals.count ?? data.count}`} />
            <Total label="Дистанция" value={`${data.totals.distance_km ?? 0} км`} />
            <Total label="Время" value={`${data.totals.duration_hours ?? 0} ч`} />
            <Total label="Σ TSS" value={`${data.totals.tss ?? 0}`} />
          </div>

          <div className="overflow-x-auto rounded-card border border-surface-border bg-surface shadow-card">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-surface-border text-left text-xs uppercase tracking-wide text-ink-faint">
                  <th className="px-4 py-2.5 font-medium">Дата</th>
                  <th className="px-4 py-2.5 font-medium">Спорт</th>
                  <th className="px-4 py-2.5 text-right font-medium">Мин</th>
                  <th className="hidden px-4 py-2.5 text-right font-medium sm:table-cell">Км</th>
                  <th className="px-4 py-2.5 text-right font-medium">TSS</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((activity) => (
                  <ActivityTableRows
                    key={activity.activity_id}
                    activity={activity}
                    profileFtp={profileData?.profile?.ftp}
                    onSelect={openActivity}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}

      {data && !data.has_data ? (
        <div className="rounded-card border border-surface-border bg-surface p-6 text-center shadow-card">
          <div className="text-lg font-semibold text-ink">Нет активностей</div>
          <p className="mt-1 text-sm text-ink-soft">
            Синхронизируйте настроенный источник, чтобы увидеть тренировки.
          </p>
        </div>
      ) : null}

      {selected ? (
        <ActivityCardModal
          activity={selected}
          onClose={closeActivity}
          onChanged={() => mutate()}
        />
      ) : (
        <Suspense fallback={null}>
          <LinkedActivity onClose={focusPage} onChanged={() => mutate()} />
        </Suspense>
      )}
    </main>
  );
}

function LinkedActivity({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const router = useRouter();
  const id = useSearchParams().get("activity_id");
  const { data, error, isLoading } = useSWR<{ activity: Activity }>(
    id ? `/api/activities/${encodeURIComponent(id)}?defer_garmin_swim=true` : null,
    fetcher,
    { shouldRetryOnError: false },
  );
  const close = useCallback(() => {
    router.replace("/activities", { scroll: false });
    onClose();
  }, [router, onClose]);

  if (error) return <p role="alert" className="text-sm text-tone-danger">Не удалось открыть выбранную активность.</p>;
  if (isLoading) return <p role="status" className="text-sm text-ink-soft">Открываем активность…</p>;
  if (!data) return null;
  return <ActivityCardModal key={data.activity.activity_id} activity={data.activity} detailsLoaded onClose={close} onChanged={onChanged} />;
}

const GRADE_CLASSES: Record<string, string> = {
  A: "border-tone-success/30 bg-tone-success/15 text-tone-success",
  B: "border-tone-success/20 bg-tone-success/10 text-tone-success",
  C: "border-tone-warning/30 bg-tone-warning/15 text-tone-warning",
  D: "border-tone-warning/40 bg-tone-warning/20 text-tone-warning",
  E: "border-tone-danger/30 bg-tone-danger/15 text-tone-danger",
};

function ActivityTableRows({
  activity,
  profileFtp,
  onSelect,
}: {
  activity: Activity;
  profileFtp: number | null | undefined;
  onSelect: (activity: Activity, trigger: HTMLElement) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const hasSegments = Boolean(activity.segments?.length);

  return (
    <Fragment>
      <tr
        className="cursor-pointer border-b border-surface-border last:border-0 hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
        tabIndex={0}
        onClick={(event) => onSelect(activity, event.currentTarget)}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget || (event.key !== "Enter" && event.key !== " ")) return;
          event.preventDefault();
          onSelect(activity, event.currentTarget);
        }}
      >
        <td className="px-4 py-2.5 text-ink-soft">{activity.date_label ?? activity.date}</td>
        <td className="px-4 py-2.5 text-ink">
          <div>{activity.group_label ?? activity.sport_label ?? activity.sport}</div>
          {hasSegments ? (
            <button
              type="button"
              aria-expanded={expanded}
              aria-label={`${expanded ? "Скрыть" : "Показать"} этапы: ${activity.group_label}`}
              className="mt-1 text-xs font-medium text-tone-neutral hover:underline"
              onClick={(event) => {
                event.stopPropagation();
                setExpanded((current) => !current);
              }}
            >
              {expanded ? "Скрыть этапы" : `Показать этапы · ${activity.segments?.length}`}
            </button>
          ) : null}
        </td>
        <td className="px-4 py-2.5 text-right tabular-nums text-ink">
          {activity.duration_minutes ?? "—"}
        </td>
        <td className="hidden px-4 py-2.5 text-right tabular-nums text-ink sm:table-cell">
          {activity.distance_km ?? "—"}
        </td>
        <td className="px-4 py-2.5 text-right tabular-nums font-medium text-ink">
          {activity.tss ?? "—"}
          {tssProvenanceLabel(activity) ? (
            <div className="text-[11px] font-normal normal-case tabular-nums text-ink-faint">
              {tssProvenanceLabel(activity)}
            </div>
          ) : null}
          {ftpDriftHint(activity, profileFtp) ? (
            <div className="text-[11px] font-normal normal-case text-tone-warning">
              {ftpDriftHint(activity, profileFtp)}
            </div>
          ) : null}
        </td>
      </tr>
      {expanded ? <MultisportSegments activity={activity} onSelect={onSelect} /> : null}
    </Fragment>
  );
}

function MultisportSegments({
  activity,
  onSelect,
}: {
  activity: Activity;
  onSelect: (activity: Activity, trigger: HTMLElement) => void;
}) {
  if (!activity.segments?.length) return null;

  return (
    <tr className="border-b border-surface-border bg-surface-muted/50">
      <td colSpan={5} className="px-4 py-3">
        <div className="text-xs font-semibold uppercase tracking-wide text-ink-faint">
          Этапы триатлона
        </div>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {activity.segments.map((segment, index) => (
            <button
              type="button"
              key={segment.activity_id}
              aria-label={`Открыть этап: ${segment.sport_label ?? segment.sport}`}
              onClick={(event) => onSelect(segment, event.currentTarget)}
              className="rounded-lg border border-surface-border bg-surface px-3 py-2 text-left transition hover:border-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <div className="text-xs font-medium text-ink">
                {index + 1}. {segment.sport_label ?? segment.sport}
              </div>
              <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-ink-soft">
                <span>{segment.duration_minutes ?? "—"} мин</span>
                <span>{segment.distance_km ?? "—"} км</span>
                <span>{segment.tss ?? "—"} TSS</span>
              </div>
            </button>
          ))}
        </div>
      </td>
    </tr>
  );
}

function ActivityCardModal({
  activity,
  detailsLoaded = false,
  onClose,
  onChanged,
}: {
  activity: Activity;
  detailsLoaded?: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [tags, setTags] = useState<string[]>(activity.tags ?? []);
  const [newTag, setNewTag] = useState("");
  const [draftNotes, setDraftNotes] = useState(activity.coach_notes ?? "");
  const [intervals, setIntervals] = useState<ActivityIntervals | null | undefined>(
    activity.intervals,
  );
  const fallbackIntervals = useRef(activity.intervals);
  const [powerCurve, setPowerCurve] = useState<ActivityPowerCurve | null | undefined>(
    activity.power_curve,
  );
  const fallbackPowerCurve = useRef(activity.power_curve);
  const [planVsFact, setPlanVsFact] = useState<PlanVsFact | null | undefined>(
    activity.plan_vs_fact,
  );
  const fallbackPlanVsFact = useRef(activity.plan_vs_fact);
  const [swimSeriesFact, setSwimSeriesFact] = useState<Activity["swim_series_fact"]>(null);
  const [swimSeriesStatus, setSwimSeriesStatus] = useState<"idle" | "loading" | "unavailable">("idle");
  const [sessionId, setSessionId] = useState<string | null | undefined>(activity.session_id);
  const [sessionProjection, setSessionProjection] = useState(activity.session_projection);
  const [plannedIntervals, setPlannedIntervals] = useState<
    PlanVsFactStep[] | null | undefined
  >(activity.planned_intervals);
  const fallbackPlannedIntervals = useRef(activity.planned_intervals);
  const [detailLoading, setDetailLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const suppliedDetails = useRef(detailsLoaded ? { activity } : null);

  useEffect(() => {
    closeButton.current?.focus();
    function dismiss(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.defaultPrevented) onClose();
    }

    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [onClose]);

  const id = encodeURIComponent(activity.activity_id);
  const feedback = activity.feedback;
  const garminLaps =
    intervals?.source === "garmin"
      ? intervals.intervals
      : (intervals?.garmin_laps ?? []);
  const detectedIntervals =
    intervals?.source === "intervals" ? intervals.intervals : [];
  const hasTimelineAlignment = planVsFact?.alignment_mode === "timeline";
  const comparisonMatches =
    hasTimelineAlignment && planVsFact?.step_matches.length
      ? planVsFact.step_matches
      : (planVsFact?.matches ?? []);
  const plannedStrip = plannedStripSegments(plannedIntervals);
  const factStrip = hasTimelineAlignment
    ? matchedFactStripSegments(comparisonMatches)
    : factStripSegments(intervals?.intervals ?? []);
  const stripScale = Math.max(
    plannedStrip.reduce((sum, segment) => sum + segment.seconds, 0),
    factStrip.reduce((sum, segment) => sum + segment.seconds, 0),
    1,
  );

  useEffect(() => {
    let cancelled = false;
    setDetailLoading(true);
    setSwimSeriesStatus("idle");
    const request = suppliedDetails.current
      ? Promise.resolve(suppliedDetails.current)
      : fetcher<{ activity: Activity }>(`/api/activities/${id}?defer_garmin_swim=true`);
    request
      .then((res) => {
        if (!cancelled) {
          setIntervals(res.activity.intervals ?? null);
          setPowerCurve(res.activity.power_curve ?? null);
          setPlanVsFact(res.activity.plan_vs_fact ?? null);
          setSwimSeriesFact(res.activity.swim_series_fact ?? null);
          if (res.activity.swim_series_pending) {
            setSwimSeriesStatus("loading");
            void fetcher<SwimSeriesFactResponse>(`/api/activities/${id}/swim-series`)
              .then(({ swim_series_fact }) => {
                if (cancelled) return;
                setSwimSeriesFact(swim_series_fact);
                setSwimSeriesStatus(swim_series_fact ? "idle" : "unavailable");
              })
              .catch(() => {
                if (!cancelled) setSwimSeriesStatus("unavailable");
              });
          }
          setPlannedIntervals(res.activity.planned_intervals ?? null);
          setSessionId(res.activity.session_id);
          setSessionProjection(res.activity.session_projection ?? null);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setIntervals(fallbackIntervals.current ?? null);
          setPowerCurve(fallbackPowerCurve.current ?? null);
          setPlanVsFact(fallbackPlanVsFact.current ?? null);
          setSwimSeriesFact(null);
          setPlannedIntervals(fallbackPlannedIntervals.current ?? null);
          setSessionId(activity.session_id);
          setSessionProjection(activity.session_projection ?? null);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setDetailLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [id, activity.session_id, activity.session_projection]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Не удалось выполнить действие");
    } finally {
      setBusy(false);
    }
  }

  function addTag() {
    const tag = newTag.trim();
    if (!tag) return;
    void run(async () => {
      const res = await postJSON<{ tags: string[] }>(`/api/activities/${id}/tags`, { tag });
      setTags(res.tags);
      setNewTag("");
    });
  }

  function removeTag(tag: string) {
    void run(async () => {
      const res = await deleteJSON<{ tags: string[] }>(
        `/api/activities/${id}/tags/${encodeURIComponent(tag)}`,
      );
      setTags(res.tags);
    });
  }

  function analyze() {
    void run(async () => {
      const res = await postJSON<{ coach_notes: string }>(
        `/api/activities/${id}/analyze`,
        {},
      );
      setDraftNotes(res.coach_notes);
    });
  }

  function saveNotes() {
    void run(async () => {
      const res = await putJSON<{ coach_notes: string }>(
        `/api/activities/${id}/coach-notes`,
        { body: draftNotes, source: "coach" },
      );
      setDraftNotes(res.coach_notes);
    });
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onClick={onClose}
    >
      <div
        className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-card border border-surface-border bg-surface p-5 shadow-card"
        role="dialog"
        aria-label="Карточка активности"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-lg font-semibold text-ink">
              {activity.sport_label ?? activity.sport} · {activity.date_label ?? activity.date}
            </div>
            <div className="mt-0.5 text-xs text-ink-faint">
              {activity.duration_minutes ?? "—"} мин · {activity.distance_km ?? "—"} км ·{" "}
              {activity.tss ?? "—"} TSS
            </div>
          </div>
          <button
            type="button"
            ref={closeButton}
            aria-label="Закрыть карточку активности"
            onClick={onClose}
            className="rounded px-2 py-1 text-sm text-ink-soft hover:bg-surface hover:text-ink"
          >
            ✕
          </button>
        </div>

        <div className="mt-4 rounded-md border border-surface-border bg-surface p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
            Оценка тренировки
          </div>
          {feedback ? (
            <div className="mt-2 flex flex-wrap items-center gap-3">
              {feedback.grade ? (
                <span
                  className={`rounded border px-2 py-0.5 text-sm font-bold ${
                    GRADE_CLASSES[feedback.grade] ?? "text-ink"
                  }`}
                >
                  {feedback.grade}
                </span>
              ) : null}
              <span className="text-sm text-ink">
                RPE {feedback.session_rpe_1_10 ?? "—"}/10
              </span>
              {feedback.foster_load != null ? (
                <span className="text-sm text-ink-soft">
                  нагрузка {feedback.foster_load} AU
                </span>
              ) : null}
              {feedback.quality_rating_1_5 != null ? (
                <span className="text-sm text-ink-soft">
                  качество {feedback.quality_rating_1_5}/5
                </span>
              ) : null}
              {feedback.note ? (
                <p className="w-full text-sm text-ink-soft">{feedback.note}</p>
              ) : null}
            </div>
          ) : (
            <p className="mt-2 text-sm text-ink-soft">
              Фидбек ещё не заполнен — он появится на экране «Сегодня».
            </p>
          )}
        </div>

        <SessionProjectionSummary
          sessionId={sessionId}
          projection={sessionProjection}
        />

        {swimSeriesFact ? <SwimSeriesComparison fact={swimSeriesFact} /> : null}
        {swimSeriesStatus !== "idle" ? (
          <p role="status" className="mt-4 text-sm text-ink-soft">
            {swimSeriesStatus === "loading" ? "Сверяем серии с Garmin…" : "Разбор серий Garmin недоступен."}
          </p>
        ) : null}

        <div className="mt-4 rounded-md border border-surface-border bg-surface p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
            Структура тренировки
          </div>
          {garminLaps.length > 0 ? (
            <div className="mt-2">
              <p className="text-xs text-ink-faint">
                {STRUCTURE_SOURCE_LABELS.garmin}
              </p>
              <ActivityIntervalList items={garminLaps} isSwim={activity.sport === "swim"} />
            </div>
          ) : null}
          {detectedIntervals.length > 0 ? (
            <div className="mt-3 border-t border-surface-border pt-3">
              <p className="text-xs text-ink-faint">
                {STRUCTURE_SOURCE_LABELS.intervals}
              </p>
              <ActivityIntervalList items={detectedIntervals} isSwim={activity.sport === "swim"} />
            </div>
          ) : null}
          {detailLoading && intervals === undefined ? (
            <p className="mt-2 text-sm text-ink-soft">Загружаем интервалы…</p>
          ) : garminLaps.length === 0 && detectedIntervals.length === 0 ? (
            <p className="mt-2 text-sm text-ink-soft">
              {intervals
                ? "Интервалы не детектированы."
                : "Интервалы недоступны для этой активности."}
            </p>
          ) : null}
        </div>

        {detailLoading && planVsFact === undefined ? (
          <div className="mt-4 rounded-md border border-surface-border bg-surface p-3">
            <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
              План и факт
            </div>
            <p className="mt-2 text-sm text-ink-soft">Загружаем план и факт…</p>
          </div>
        ) : planVsFact ? (
          <div className="mt-4 rounded-md border border-surface-border bg-surface p-3">
            <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
              План и факт
            </div>
            {intervals?.compliance != null && intervals.compliance > 0 ? (
              <div className="mt-1 text-xs text-ink-soft">
                Intervals.icu: соответствие {Math.round(intervals.compliance)}%
              </div>
            ) : null}
            {planVsFact.summary.planned_duration_minutes != null ||
            planVsFact.summary.planned_tss != null ? (
              <div className="mt-2 rounded border border-surface-border bg-surface-muted/30 px-2.5 py-2 text-xs text-ink-soft">
                {planVsFact.summary.planned_duration_minutes != null &&
                planVsFact.summary.actual_duration_minutes != null ? (
                  <div>
                    Длительность: факт {Math.round(planVsFact.summary.actual_duration_minutes)} / план {Math.round(planVsFact.summary.planned_duration_minutes)} мин
                  </div>
                ) : null}
                {planVsFact.summary.planned_tss != null && planVsFact.summary.actual_tss != null ? (
                  <div className="mt-0.5">
                    Нагрузка: факт {Math.round(planVsFact.summary.actual_tss)} / план {Math.round(planVsFact.summary.planned_tss)} TSS
                  </div>
                ) : null}
              </div>
            ) : null}
            {hasTimelineAlignment ? (
              <div className="mt-2 rounded border border-surface-border bg-surface-muted/30 px-2.5 py-2">
                <div className="text-sm font-medium text-ink">
                  Этапы по длительности: {planVsFact.summary.matched_steps} из{" "}
                  {planVsFact.summary.planned_steps}
                </div>
                <div className="mt-0.5 text-xs text-ink-soft">
                  Рабочие этапы: {planVsFact.summary.matched} из{" "}
                  {planVsFact.summary.planned_work_steps} · факт разделён на{" "}
                  {formatActualPartCount(planVsFact.summary.actual_intervals)}
                </div>
                <div className="mt-1 text-xs text-ink-faint">
                  Соседние фактические участки объединяются, если вместе образуют
                  один этап плана.
                </div>
                {planVsFact.summary.intensity_assessed ? (
                  <div className="mt-1 text-xs text-ink-soft">
                    По интенсивности в цели: {planVsFact.summary.intensity_within} из{" "}
                    {planVsFact.summary.intensity_assessed}
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="mt-2 text-xs text-ink-soft">
                Рабочие этапы: {planVsFact.summary.matched} из{" "}
                {planVsFact.summary.planned_work_steps} · найдено{" "}
                {formatActualPartCount(planVsFact.summary.actual_intervals)}
              </div>
            )}
            {plannedStrip.length || factStrip.length ? (
              <div className="mt-3 space-y-2">
                {plannedStrip.length ? (
                  <StripBar
                    segments={plannedStrip}
                    scaleSeconds={stripScale}
                    label="План"
                  />
                ) : null}
                {factStrip.length ? (
                  <StripBar
                    segments={factStrip}
                    scaleSeconds={stripScale}
                    label="Факт"
                  />
                ) : null}
                {hasTimelineAlignment ? (
                  <div className="flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-ink-faint">
                    <span>Ширина: длительность этапа</span>
                    <span>Высота: интенсивность относительно порога</span>
                    <span>Цвет факта: попадание в цель</span>
                    <span>Тонкие линии: исходные участки</span>
                  </div>
                ) : null}
              </div>
            ) : null}
            {planVsFact.plan_replanned_after_delivery ? (
              <p className="mt-2 text-xs text-tone-warning">
                Возможен рассинхрон с устройством: план на этот день перепланирован
                после доставки — тренировка могла выполняться по предыдущей версии.
              </p>
            ) : null}
            {comparisonMatches.length > 0 ? (
              <ol className="mt-3 space-y-2 text-sm text-ink">
                {comparisonMatches.map((match, index) => {
                  const plannedTarget = formatPlannedTarget(match.planned);
                  const actualIntensity = formatActualIntensity(match);
                  const intensityLabel = intensityStatusLabel(match);
                  const actualPartCount = match.actual?.source_interval_count ?? 1;
                  return (
                  <li
                    key={index}
                    className="rounded border border-surface-border bg-surface-muted/20 px-2.5 py-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium text-ink">
                        {planStepLabel(match.planned, index)}
                      </span>
                      <div className="flex flex-wrap gap-1">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                            match.matched
                              ? "bg-tone-success/15 text-tone-success"
                              : "bg-tone-danger/15 text-tone-danger"
                          }`}
                        >
                          {match.matched
                            ? "длительность совпала"
                            : "есть отклонение по времени"}
                        </span>
                        {intensityLabel ? (
                          <span
                            className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                              match.intensity?.status === "within"
                                ? "bg-tone-success/15 text-tone-success"
                                : "bg-tone-warning/15 text-tone-warning"
                            }`}
                          >
                            {intensityLabel}
                          </span>
                        ) : null}
                      </div>
                    </div>
                    <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-soft">
                      {match.planned.duration_seconds != null ? (
                        <span>
                          План: {formatIntervalTime(match.planned.duration_seconds)}
                        </span>
                      ) : null}
                      {match.actual && match.actual.moving_time != null ? (
                        <span className="font-medium tabular-nums text-ink">
                          Факт: {formatIntervalTime(match.actual.moving_time)}
                        </span>
                      ) : (
                        <span className="font-medium text-tone-danger">Факт: нет</span>
                      )}
                      {match.actual ? (
                        <span>{formatActualPartCount(actualPartCount)}</span>
                      ) : null}
                      {match.duration_delta != null ? (
                        <span className="tabular-nums">
                          Отклонение: {formatPlanDelta(match.duration_delta)}
                        </span>
                      ) : null}
                    </div>
                    {plannedTarget || actualIntensity || match.zone.actual != null ? (
                      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-faint">
                        {plannedTarget ? (
                          <span>Плановая цель: {plannedTarget}</span>
                        ) : null}
                        {actualIntensity ? (
                          <span>Фактическая интенсивность: {actualIntensity}</span>
                        ) : null}
                        {match.intensity?.average_heartrate != null ? (
                          <span>
                            Средний пульс: {match.intensity.average_heartrate}
                          </span>
                        ) : null}
                        {match.zone.actual != null ? (
                          <span>Зона Intervals.icu: {match.zone.actual}</span>
                        ) : null}
                      </div>
                    ) : null}
                  </li>
                  );
                })}
              </ol>
            ) : null}
          </div>
        ) : null}

        <div className="mt-4 rounded-md border border-surface-border bg-surface p-3">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
            Рекорды
          </div>
          {detailLoading && powerCurve === undefined ? (
            <p className="mt-2 text-sm text-ink-soft">Загружаем рекорды…</p>
          ) : powerCurve && powerCurve.peaks.length > 0 ? (
            <ul className="mt-2 space-y-1.5 text-sm text-ink">
              {powerCurve.peaks.map((peak) => (
                <li
                  key={peak.duration}
                  className="flex flex-wrap items-center gap-x-3 gap-y-1"
                >
                  <span className="rounded border border-surface-border bg-surface px-1.5 py-0.5 text-xs font-semibold text-ink-soft">
                    {peak.label}
                  </span>
                  {peak.watts != null ? (
                    <span className="font-medium tabular-nums">{peak.watts} Вт</span>
                  ) : (
                    <span className="text-ink-faint">—</span>
                  )}
                  {peak.watts_per_kg != null ? (
                    <span className="text-ink-soft tabular-nums">
                      {peak.watts_per_kg} Вт/кг
                    </span>
                  ) : null}
                </li>
              ))}
              {powerCurve.vo2max_5m != null ? (
                <li className="flex items-center gap-x-3 pt-1 text-xs text-ink-faint">
                  <span>VO₂max 5min {powerCurve.vo2max_5m}</span>
                </li>
              ) : null}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-ink-soft">
              {powerCurve
                ? "Пиковая мощность не детектирована."
                : "Рекорды недоступны для этой активности."}
            </p>
          )}
        </div>

        <div className="mt-4">
          <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
            Теги
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {tags.map((tag) => (
              <span
                key={tag}
                className="flex items-center gap-1 rounded-full border border-surface-border bg-surface px-2 py-0.5 text-xs text-ink"
              >
                {tag}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => removeTag(tag)}
                  className="text-ink-faint hover:text-tone-danger"
                  aria-label={`Удалить тег ${tag}`}
                >
                  ×
                </button>
              </span>
            ))}
            <input
              value={newTag}
              onChange={(event) => setNewTag(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") addTag();
              }}
              placeholder="Добавить тег…"
              className="min-w-32 flex-1 rounded border border-surface-border bg-surface px-2 py-1 text-sm text-ink"
            />
            <button
              type="button"
              disabled={busy || !newTag.trim()}
              onClick={addTag}
              className="rounded border border-surface-border px-2 py-1 text-sm text-ink hover:bg-surface"
            >
              Добавить
            </button>
          </div>
        </div>

        <div className="mt-4">
          <div className="flex items-center justify-between">
            <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
              Разбор
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={analyze}
              className="rounded border border-surface-border px-2 py-1 text-sm text-ink hover:bg-surface"
            >
              Разобрать
            </button>
          </div>
          <textarea
            value={draftNotes}
            onChange={(event) => setDraftNotes(event.target.value)}
            rows={8}
            className="mt-2 w-full resize-y rounded border border-surface-border bg-surface p-2 text-sm text-ink"
            placeholder="Здесь появится разбор или заметка тренера…"
          />
          <button
            type="button"
            disabled={busy}
            onClick={saveNotes}
            className="mt-2 rounded border border-surface-border px-3 py-1 text-sm text-ink hover:bg-surface"
          >
            Сохранить заметку
          </button>
        </div>

        {error ? <p className="mt-3 text-sm text-tone-danger">{error}</p> : null}
      </div>
    </div>
  );
}

function Total({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-card border border-surface-border bg-surface p-4 shadow-card">
      <div className="text-xs font-medium uppercase tracking-wide text-ink-faint">
        {label}
      </div>
      <div className="mt-1 text-xl font-bold text-ink">{value}</div>
    </div>
  );
}
