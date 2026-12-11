"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import useSWR from "swr";
import { fetcher } from "@/lib/api";
import { swimError } from "@/lib/swim-api";
import type { SwimProgramAnyVersionResponse, SwimProgramListResponse } from "@/lib/types";
import { ProgramStructure, ProgramSummary, metres } from "./ProgramStructure";
import { SourceView } from "./SourceView";
import { ResponsiveDisclosure } from "./ResponsiveDisclosure";
import { button, panel } from "./styles";

const versionPageSize = 8;

export function ProgramLibrary() {
  const { data, error, mutate } = useSWR<SwimProgramListResponse>("/api/swim-programs", fetcher);
  return <section className={panel} aria-label="Сохранённые программы">
    <h2 className="text-lg font-semibold text-ink">Сохранённые программы</h2>
    {error ? <div role="alert" className="mt-2 text-sm border-l-2 border-tone-warning pl-3 text-ink">{swimError(error)} <button type="button" className={button} onClick={() => void mutate()}>Повторить чтение библиотеки</button></div> : !data ? <p role="status" className="mt-2 text-sm text-ink-soft">Загружаем библиотеку…</p> : data.items.length ? <ul className="mt-3 space-y-3">{data.items.map(item => <li key={item.program_id}>
      <Link className="break-words text-sm text-accent underline" href={`/coach/swim?program=${item.program_id}&revision=${item.revision}`}>{item.title}</Link>
      <p className="mt-1 text-sm text-ink-soft">Версия {item.revision} · тренировок: {item.workout_count} · {item.distance_meters === null ? `Дистанция неизвестна; фиксированная часть ${metres(item.known_distance_meters)}` : metres(item.distance_meters)}</p>
    </li>)}</ul> : <p className="mt-2 text-sm text-ink-soft">После подтверждения программа появится здесь.</p>}
  </section>;
}

export function SavedProgram({ programId, revision, draftId, workoutId }: {
  workoutId?: string | null;
  programId: string;
  revision: string | null;
  draftId?: string;
}) {
  const [visibleCount, setVisibleCount] = useState(versionPageSize);
  const invalid = revision !== null && !/^[1-9]\d*$/.test(revision);
  const encodedProgramId = encodeURIComponent(programId);
  const latestHref = `/coach/swim?program=${encodedProgramId}`;
  const libraryPath = `/api/swim-programs/${encodedProgramId}`;
  // api-contract: exclude immutable selected-ID/latest read; populated HTTP and browser version navigation cover it.
  const latest = useSWR<SwimProgramAnyVersionResponse>(libraryPath, fetcher);
  // api-contract: exclude immutable selected-ID/history read; populated V1/V2 HTTP and browser readback cover this path.
  const selected = useSWR<SwimProgramAnyVersionResponse>(revision && !invalid ? `${libraryPath}/versions/${revision}` : null, fetcher);
  const { data, error, mutate } = revision === null ? latest : selected;
  const openedRevision = data?.revision;
  const cachedHead = latest.data?.revision;
  const refreshLatest = latest.mutate;
  useEffect(() => {
    if (openedRevision !== undefined && cachedHead !== undefined && openedRevision > cachedHead) {
      void refreshLatest();
    }
  }, [openedRevision, cachedHead, refreshLatest]);
  if (invalid || error) return <div role="alert" className={panel}>
    <p>{invalid ? "Номер версии должен быть положительным целым числом." : swimError(error)}</p>
    <div className="mt-3 flex flex-wrap gap-2">
      {!invalid ? <button type="button" className={button} onClick={() => void mutate()}>Повторить чтение версии</button> : null}
      {revision !== null ? <Link className={button} href={latestHref}>Последняя версия</Link> : null}
    </div>
  </div>;
  if (!data) return <p role="status" className="text-sm text-ink-soft">Читаем сохранённую версию…</p>;
  const latestRevision = latest.data && latest.data.revision >= data.revision
    ? latest.data.revision
    : undefined;
  // The library appends each confirmed version to a continuous history starting at 1.
  const knownHead = latestRevision ?? data.revision;
  const revisions = Array.from(
    { length: Math.min(visibleCount, knownHead) }, (_, index) => knownHead - index,
  );
  if (!revisions.includes(data.revision)) revisions.push(data.revision);
  return <>
    <section className={panel} aria-label="Сохранённая версия">
      <h2 className="break-words text-xl font-semibold text-ink">{data.document.title}</h2>
      <p role="status" className="mt-2 text-sm text-ink">Сохранённая версия {data.revision} · {new Date(data.confirmed_at).toLocaleString("ru-RU")}</p>
      <p className="mt-1 text-sm text-ink-soft">Прочитана из библиотеки. Для повторного открытия Коуч не вызывается.</p>
      <nav className="mt-4" aria-label="Версии программы">
        <h3 className="text-sm font-semibold text-ink">Версии</h3>
        <ul className="mt-2 flex flex-wrap gap-2">
          {revisions.map(number => {
            const label = `Версия ${number}${number === latestRevision ? " · последняя" : ""}`;
            return <li key={number}>
              {number === data.revision
                ? <span aria-current="page" className="inline-flex min-h-11 items-center rounded-lg border border-accent bg-surface-muted px-3 text-sm font-medium text-ink">{label} · открыта</span>
                : <Link className={`${button} inline-flex items-center`} href={`${latestHref}&revision=${number}`}>{label}</Link>}
            </li>;
          })}
        </ul>
        {latest.error ? <div role="alert" className="mt-2 text-sm text-ink-soft">
          Не удалось обновить список версий. <button type="button" className={button} onClick={() => void latest.mutate()}>Повторить чтение списка</button>
        </div> : latestRevision === undefined ? <p role="status" className="mt-2 text-sm text-ink-soft">Читаем список версий…</p> : null}
        {knownHead > visibleCount ? <button type="button" className={`${button} mt-2`} onClick={() => setVisibleCount(count => count + versionPageSize)}>Показать более ранние версии</button> : null}
      </nav>
      <div className="mt-4 flex flex-wrap gap-2">
        <Link className={button} href={`/planning/swim?program=${data.program_id}&revision=${data.revision}`}>Назначить даты</Link>
        {draftId ? <Link className={button} href={`/coach/swim?draft=${encodeURIComponent(draftId)}`}>Открыть текущий черновик</Link> : null}
      </div>
      {draftId ? <p className="mt-2 text-sm text-ink-soft">Для названия в календаре измените название тренировки в черновике и сохраните новую версию.</p> : null}
    </section>
    <ProgramSummary document={data.document} summary={data.summary} />
    <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]"><ResponsiveDisclosure title="Исходник сохранённой программы"><SourceView text={data.document.source_text} /></ResponsiveDisclosure><ProgramStructure document={data.document} summary={data.summary} showSummary={false} focusWorkout={workoutId} /></div>
  </>;
}
