"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { ApiError, fetcher } from "@/lib/api";
import { swimError } from "@/lib/swim-api";
import type { SwimImportDraftResponse, SwimImportListResponse } from "@/lib/types";
import { SourceCapture } from "./SourceCapture";
import { DraftActions, DraftMeta, draftTitle, type OnDraftChange } from "./DraftActions";
import { ProgramStructure } from "./ProgramStructure";
import { SourceView } from "./SourceView";
import { DraftWorkspace } from "./DraftWorkspace";
import { ProgramLibrary, SavedProgram } from "./ProgramLibrary";
import { ExerciseCatalog } from "./ExerciseCatalog";
import { button, panel } from "./styles";

const notices = {
  reparse: "Структура черновика заменена. Чтобы сохранить программу в библиотеку, подготовьте предпросмотр.",
  archive: "Черновик перемещён в архив.",
  restore: "Черновик восстановлен.",
  delete: "Черновик удалён.",
};

function PreviousDraft({ id, revision }: { id: string; revision: number }) {
  const [open, setOpen] = useState(false);
  // api-contract: exclude immutable private revision. Covered by the import API and integration journey.
  const { data, error } = useSWR<SwimImportDraftResponse>(
    open ? "/api/swim-imports/" + encodeURIComponent(id) + "/revisions/" + revision : null, fetcher,
  );
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className={button + " cursor-pointer"}>Предыдущая версия черновика</summary>
    {error ? <p role="alert">{swimError(error)}</p> : open && data?.import_id === id && data.revision === revision && data.document && data.summary
      ? <ProgramStructure document={data.document} summary={data.summary} />
      : open ? <p role="status">Загружаем версию…</p> : null}
  </details>;
}

export function SwimWorkspace() {
  const router = useRouter();
  const params = useSearchParams();
  const selected = params.get("draft");
  const program = params.get("program");
  const catalog = params.get("catalog") === "1";
  const archive = !selected && !program && !catalog && params.get("archive") === "1";
  const { mutate } = useSWRConfig();
  const [feedback, setFeedback] = useState<{ text: string; error: boolean; previous?: number; id: string } | null>(null);
  const feedbackRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => { setFeedback(null); }, [archive, selected, program, catalog]);
  useEffect(() => { if (feedback) feedbackRef.current?.focus(); }, [feedback]);
  const requestedGroup = selected ? params.get("last_rest") : null;
  const assignedProgram = params.get("assigned_program");
  const assignedRevision = params.get("assigned_revision");
  const savedHref = assignedProgram && assignedRevision
    ? `/coach/swim?${new URLSearchParams({ program: assignedProgram, revision: assignedRevision })}`
    : "/coach/swim";
  const { data: list, error: listError, mutate: refreshList } = useSWR<SwimImportListResponse>(
    archive ? "/api/swim-imports?archived=true" : "/api/swim-imports", fetcher, { dedupingInterval: 0 },
  );
  const programDraft = program ? list?.items.find(item => item.program_id === program) : undefined;
  // api-contract: exclude selected private UUID; populated HTTP/TS and browser readback cover this path.
  const { data: draft, error, isValidating: readingDraft, mutate: refresh } = useSWR<SwimImportDraftResponse>(
    selected ? `/api/swim-imports/${encodeURIComponent(selected)}` : null,
    fetcher,
    { dedupingInterval: 0, revalidateOnMount: true, shouldRetryOnError: cause => cause.status !== 410 },
  );
  const onChange: OnDraftChange = async (item, action, failure) => {
    // Drop stale caches even when the response was lost. Re-read all mounted views.
    await Promise.all([
      mutate("/api/swim-imports/" + encodeURIComponent(item.import_id), undefined),
      mutate("/api/swim-imports", undefined),
      mutate("/api/swim-imports?archived=true", undefined),
    ]);
    setFeedback({
      text: failure || notices[action], error: !!failure, id: item.import_id,
      previous: !failure && action === "reparse" ? item.revision : undefined,
    });
  };
  const notice = feedback && (!selected || feedback.id === selected) ? <p ref={feedbackRef} tabIndex={-1} role={feedback.error ? "alert" : "status"}
    className={"my-3 border-l-2 pl-3 text-sm text-ink " + (feedback.error ? "border-tone-warning" : "border-tone-success")}>{feedback.text}</p> : null;
  const canOpenGroup = !!requestedGroup && !draft?.archived && !error && draft?.program_id === assignedProgram
    && String(draft?.revision) === params.get("draft_revision")
    && draft?.document?.workouts.find(workout => workout.id === params.get("workout"))?.steps
      .some(step => step.kind === "group" && step.id === requestedGroup);

  return <main className="space-y-4">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-2xl font-semibold text-ink">Программы плавания</h1><p className="mt-1 text-sm text-ink-soft">Исходник тренера, проверяемый черновик и сохранённая программа.</p></div>
      <div className="flex flex-wrap gap-2"><Link href="/coach/swim?catalog=1" className={button}>Справочник упражнений</Link><Link href="/coach" className={button}>К диалогу с Коучем</Link></div>
    </header>
    {selected || program || catalog ? <>
      <div className="flex flex-wrap gap-2"><Link href="/coach/swim" className={button}>Все программы</Link></div>
      {notice}
      {catalog ? <ExerciseCatalog key={`${params.get("exercise")}/${params.get("exercise_revision")}`} exerciseId={params.get("exercise")} revision={params.get("exercise_revision")} /> : program ? <SavedProgram key={`${program}/${params.get("revision")}`} programId={program} revision={params.get("revision")} workoutId={params.get("workout")} draftId={programDraft?.import_id} /> : error instanceof ApiError && error.status === 410 ? <section className={panel}>
        <h2 className="text-xl font-semibold text-ink">Черновик удалён</h2>
        <p className="mt-2 text-sm text-ink-soft">Выберите «Все программы», чтобы вернуться к списку. Сохранённые программы остались в библиотеке.</p>
      </section> : requestedGroup && readingDraft
        ? <p role="status" className="text-sm text-ink-soft">Проверяем актуальный черновик…</p>
        : requestedGroup && (error || draft && !canOpenGroup) ? <div role="alert" className={`${panel} space-y-3`}>
        <p>Черновик изменился или недоступен. Настройки этой серии нельзя открыть из прежнего назначения.</p>
        <Link className={button} href={savedHref}>{assignedRevision ? `Открыть сохранённую версию ${assignedRevision}` : "Открыть библиотеку программ"}</Link>
      </div> : error && !draft ? <div role="alert" className={panel}>{swimError(error)} <button type="button" className={button} onClick={() => void refresh()}>Повторить чтение черновика</button></div> : !draft ? <p role="status" className="text-sm text-ink-soft">Загружаем исходник…</p> : <>
        {error ? <p role="alert" className={`${panel} border-l-2 border-tone-warning`}>Не удалось обновить черновик. Показана последняя прочитанная версия. Повторите чтение перед продолжением.</p> : null}
        {draft.archived ? <section className={panel + " space-y-3"} aria-label="Черновик в архиве">
          <h2 className="break-words text-xl font-semibold text-ink">{draftTitle(draft)}</h2>
          <p className="text-sm text-ink-soft">Черновик в архиве. Восстановите его для правок и повторного разбора.</p>
          {error ? <button type="button" className={button} onClick={() => void refresh()}>Обновить черновик</button> : null}
          <DraftActions draft={draft} disabled={!!error} onChange={onChange} />
          <SourceView text={draft.source_text} />
          {draft.document && draft.summary ? <ProgramStructure document={draft.document} summary={draft.summary} /> : null}
        </section> : <>
        {!error && feedback?.id === draft.import_id && feedback.previous !== undefined ? <PreviousDraft id={draft.import_id} revision={feedback.previous} /> : null}
        <DraftWorkspace key={draft.import_id} draft={draft} readError={!!error} onChange={onChange}
          focusLastRest={canOpenGroup ? requestedGroup ?? undefined : undefined}
          onLastRestOpened={() => router.replace(`/coach/swim?draft=${encodeURIComponent(draft.import_id)}`, { scroll: false })}
          reload={async () => {
        // api-contract: exclude: selected private UUID; populated HTTP and browser draft readback cover this path.
        const current = await fetcher<SwimImportDraftResponse>(`/api/swim-imports/${encodeURIComponent(draft.import_id)}`);
        await refresh(current, { revalidate: false }); void refreshList();
      }} onSaved={version => { router.push(`/coach/swim?program=${version.program_id}&revision=${version.revision}`); }} /></>}</>}
    </> : <>
      <SourceCapture onCaptured={captured => { void refreshList(); router.replace(`/coach/swim?draft=${captured.import_id}`); }} />
      <section className={panel} aria-label="Черновики программ">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold text-ink">Продолжить работу</h2>
          <nav aria-label="Списки черновиков" className="flex flex-wrap gap-1 rounded-lg bg-surface-muted p-1">
            {[{ label: "Активные", href: "/coach/swim", active: !archive }, { label: "Архив", href: "/coach/swim?archive=1", active: archive }].map(tab =>
              <Link key={tab.href} href={tab.href} scroll={false} aria-current={tab.active ? "page" : undefined}
                className={"flex min-h-11 items-center rounded-lg px-3 text-sm focus:outline-none focus:ring-2 focus:ring-accent " + (tab.active ? "bg-surface font-semibold text-ink shadow-card" : "text-ink-soft hover:underline")}>{tab.label}</Link>
            )}
          </nav>
        </div>
        {notice}
        {listError ? <div role="alert" className="mt-2 text-sm border-l-2 border-tone-warning pl-3 text-ink">{swimError(listError)} <button type="button" className={button} onClick={() => void refreshList()}>Повторить чтение</button></div> : !list ? <p role="status" className="mt-2 text-sm text-ink-soft">Загружаем список…</p> : list.items.length ? <ul className="mt-3 divide-y divide-surface-border">{list.items.map(item => <li key={item.import_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
          <div className="min-w-0 flex-auto">
            <Link className="break-words font-medium text-ink underline underline-offset-4 hover:decoration-2 focus:outline-none focus:ring-2 focus:ring-ink" href={"/coach/swim?draft=" + item.import_id}>{draftTitle(item)}</Link>
            <DraftMeta draft={item} />
          </div>
          <DraftActions draft={item} disabled={false} onChange={onChange} />
          {!archive && feedback?.id === item.import_id && feedback.previous !== undefined ? <div className="w-full min-w-0">
            <PreviousDraft id={item.import_id} revision={feedback.previous} />
          </div> : null}
        </li>)}</ul> : <p className="mt-2 text-sm text-ink-soft">{archive ? "Архив пуст." : "Сохранённые исходники появятся здесь."}</p>}
      </section>
      <ProgramLibrary />
    </>}
  </main>;
}
