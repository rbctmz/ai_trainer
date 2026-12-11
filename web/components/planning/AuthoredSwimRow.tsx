import Link from "next/link";
import { ActivityDetailLink } from "@/components/activities/ActivityDetailLink";
import { metres } from "@/components/swim/ProgramStructure";
import type { SwimCalendarRow } from "@/lib/types";

export function AuthoredSwimRow({ row, showDate = false, today = false }: {
  row: SwimCalendarRow; showDate?: boolean; today?: boolean;
}) {
  const program = new URLSearchParams({ program: row.program_id, revision: String(row.program_revision) });
  if (today) program.set("workout", row.workout_id);
  const distance = row.distance_meters === null
    ? `Дистанция неизвестна · известно ${metres(row.known_distance_meters)}`
    : metres(row.distance_meters);
  return <div className="space-y-1 break-words text-sm">
    <p className="font-medium text-ink">
      {showDate ? <time dateTime={row.date} className="mr-2">{row.date}</time> : null}
      <Link href={`/coach/swim?${program}`}
        className={today ? "text-xl font-semibold text-ink underline underline-offset-2" : "text-ink underline"}>
        {row.title}
      </Link>
    </p>
    <p className="text-ink-soft">
      Тренировка тренера · версия {row.program_revision} · {row.environment === "pool" ? `бассейн ${row.pool_length_meters} м` : "открытая вода"} · {distance}
    </p>
    {row.source_week_label ? <p className="text-ink-soft">Неделя тренера «{row.source_week_label}»</p> : null}
    <p className="text-ink-soft">{row.fact ? "Плановый TSS неизвестен" : "Длительность и TSS неизвестны"}</p>
    {row.fact ? (
      <div className="space-y-1">
        <p className="flex flex-wrap gap-x-2 gap-y-1 text-ink">
          <strong>Выполнено</strong>
          <span>{row.fact.duration_minutes == null ? "Длительность неизвестна" : `${row.fact.duration_minutes.toLocaleString("ru-RU")} мин`}</span>
          <span>{row.fact.tss == null ? "Фактический TSS неизвестен" : `${row.fact.tss.toLocaleString("ru-RU")} TSS`}</span>
        </p>
        <ActivityDetailLink
          activityId={row.fact.activity_id}
          origin={today ? "today" : { day: row.date }}
          className="text-ink underline underline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          Открыть активность
        </ActivityDetailLink>
      </div>
    ) : null}
    {row.date_review_reason ? <p className="border-l-2 border-tone-warning pl-2 text-ink">
      {row.date_review_reason} Проверьте дату в календаре.
    </p> : null}
    {row.distance_compatibility === "incompatible" ? <p className="text-tone-warning">Проверьте длину отрезков для этого бассейна.</p> : null}
  </div>;
}
