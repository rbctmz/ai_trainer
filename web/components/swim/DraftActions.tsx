"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { swimError, swimPost } from "@/lib/swim-api";
import type {
  SwimImportDraftResponse, SwimImportLifecycleRequest, SwimImportLifecycleResponse,
  SwimImportReparseRequest, SwimImportReparseResponse, SwimImportReparseConfirmRequest,
} from "@/lib/types";
import { ProgramStructure, ProgramSummary, metres } from "./ProgramStructure";
import { button, input, panel, primary } from "./styles";

type Draft = SwimImportDraftResponse;
type Action = SwimImportLifecycleRequest["action"] | "reparse";
export type OnDraftChange = (draft: Draft, action: Action, error?: string) => Promise<void>;

export function draftTitle(draft: Draft): string {
  return draft.document?.title || draft.source_week_label || draft.source_label || "Исходник тренера";
}

export function DraftMeta({ draft }: { draft: Draft }) {
  const distance = draft.summary?.distance_meters;
  return <p className="mt-1 break-words text-sm text-ink-soft">
    {draft.document ? distance == null ? "Дистанция неизвестна" : metres(distance) : "Без разбора"}
    {" · "}{new Date(draft.updated_at).toLocaleString("ru-RU")}
  </p>;
}

const labels = {
  reparse: "Разобрать заново", archive: "Архивировать",
  restore: "Восстановить", delete: "Удалить черновик",
};
const headings = {
  reparse: "Разобрать заново", archive: "Архивировать черновик?",
  restore: "Восстановить черновик?", delete: "Удалить черновик?",
};
const descriptions = {
  reparse: "Коуч заново прочитает сохранённый исходник. Вы сможете сравнить варианты до замены. При замене ручные правки останутся в предыдущей версии.",
  archive: "Черновик исчезнет из активных. Вы сможете восстановить его в разделе «Архив» вместе с исходником и правками.",
  restore: "Черновик вернётся в список активных вместе с исходником и всеми правками.",
  delete: "Черновик, исходник и правки станут недоступны по этой ссылке и в списках. Восстановить их через приложение нельзя. Чтобы вернуться к ним позже, используйте архив.",
};

export function DraftActions({ draft, disabled, onChange }: {
  draft: Draft; disabled: boolean; onChange: OnDraftChange;
}) {
  // Pin the reviewed document. A background refresh must never retarget the confirmation.
  const [selection, select] = useState<{ draft: Draft; action: Action } | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  function close() {
    select(null);
    requestAnimationFrame(() => trigger.current?.focus());
  }
  function actionButton(action: Action) {
    return <button type="button" disabled={disabled} aria-haspopup="dialog"
      className={action === "delete" ? "min-h-11 rounded-lg px-2 text-sm text-ink-soft underline-offset-4 hover:text-ink hover:underline focus:outline-none focus:ring-2 focus:ring-accent disabled:opacity-50" : button}
      onClick={event => { trigger.current = event.currentTarget; select({ action, draft }); }}>
      {labels[action]}
    </button>;
  }
  return <>
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      {draft.document && !draft.archived ? actionButton("reparse") : null}
      {actionButton(draft.archived ? "restore" : "archive")}
      {actionButton("delete")}
    </div>
    {selection ? <DraftDialog {...selection} close={close} onChange={onChange}
      stale={disabled || selection.draft.revision !== draft.revision} /> : null}
  </>;
}

function DraftDialog({ draft, action, stale, close, onChange }: {
  draft: Draft; action: Action; stale: boolean; close: () => void; onChange: OnDraftChange;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<SwimImportReparseResponse | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const path = "/api/swim-imports/" + encodeURIComponent(draft.import_id);
  const proposing = action === "reparse" && !result?.candidate_id;
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  useEffect(() => {
    if (result || error) heading.current?.focus();
  }, [result, error]);

  async function submit() {
    if (pending || stale) return;
    setPending(true);
    setError("");
    const base = { request_id: crypto.randomUUID(), expected_revision: draft.revision };
    try {
      if (action !== "reparse") {
        const request: SwimImportLifecycleRequest = { ...base, action };
        await swimPost<SwimImportLifecycleResponse>(path + "/lifecycle", request);
      } else if (result?.candidate_id) {
        const request: SwimImportReparseConfirmRequest = { ...base, candidate_id: result.candidate_id };
        await swimPost<Draft>(path + "/reparse/confirm", request);
      } else {
        const request: SwimImportReparseRequest = {
          ...base, chat_id: result?.chat_id ?? null,
          message: result ? message.trim() : "Разбери заново сохранённый исходник тренера. Перенеси все тренировки и серии. Неясные места оставь вопросами.",
        };
        const proposal = await swimPost<SwimImportReparseResponse>(path + "/reparse", request);
        if (!dialog.current?.open) return;
        if (proposal.import_id !== draft.import_id || proposal.revision !== draft.revision ||
            !!proposal.candidate_id !== !!proposal.document || !!proposal.candidate_id !== !!proposal.summary) {
          throw new Error("Unbound reparse proposal");
        }
        setMessage("");
        setResult(proposal);
        setPending(false);
        return;
      }
    } catch (cause) {
      if (proposing && !dialog.current?.open) return;
      if (proposing && !(cause instanceof ApiError && [409, 410].includes(cause.status))) {
        setError(swimError(cause));
        setPending(false);
        return;
      }
      close();
      await onChange(draft, action, swimError(cause));
      return;
    }
    close();
    await onChange(draft, action);
  }

  return <dialog ref={dialog} aria-labelledby="swim-action-heading"
    onCancel={event => { event.preventDefault(); if (!pending || proposing) close(); }}
    className={panel + " m-auto max-h-[90dvh] w-[calc(100%-2rem)] overflow-y-auto break-words text-ink backdrop:bg-black/50 " + (result?.document ? "max-w-3xl" : "max-w-md")}>
    <h2 ref={heading} id="swim-action-heading" tabIndex={-1} className="text-xl font-semibold">{headings[action]}</h2>
    <div className="my-4 rounded-lg bg-surface-muted p-3">
      <p className="font-semibold">{draftTitle(draft)}</p>
      <DraftMeta draft={draft} />
      {draft.source_label && draft.source_label !== draftTitle(draft)
        ? <p className="mt-1 text-sm text-ink-soft">{draft.source_label}</p> : null}
    </div>
    <p className="text-sm">{descriptions[action]}</p>
    {action === "delete" ? <p className="mt-2 text-sm text-ink-soft">Служебная история останется в хранилище.</p> : null}
    <p className="mt-2 text-sm text-ink-soft">Сохранённые программы в библиотеке не изменятся.</p>
    {result ? <p role="status" className="mt-4 whitespace-pre-wrap text-sm">{result.message}</p> : null}
    {result?.document && result.summary && draft.document && draft.summary ? <div className="mt-4 space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <section aria-label="Сейчас" className="min-w-0 rounded-lg border border-surface-border p-3">
          <h3 className="font-semibold">Сейчас</h3>
          <ProgramSummary inline document={draft.document} summary={draft.summary} />
        </section>
        <section aria-label="Новый разбор" className="min-w-0 rounded-lg border border-accent p-3">
          <h3 className="font-semibold">Новый разбор</h3>
          <p className="mt-1 text-sm">{result.document.title}</p>
          <ProgramSummary inline document={result.document} summary={result.summary} />
        </section>
      </div>
      <details>
        <summary className={button + " cursor-pointer"}>Текущая структура</summary>
        <ProgramStructure document={draft.document} summary={draft.summary} showSummary={false} />
      </details>
      <ProgramStructure document={result.document} summary={result.summary} showSummary={false} />
      <p className="text-sm">Проверьте все тренировки. Замена обновит только этот черновик. Сохранить программу в библиотеку можно отдельно.</p>
    </div> : result ? <label className="mt-3 block text-sm">Ответ Коучу
      <textarea className={input + " mt-2"} disabled={pending || stale} value={message} onChange={event => setMessage(event.target.value)} />
    </label> : null}
    {pending ? <p role="status" className="mt-3 text-sm text-ink-soft">{proposing ? "Коуч разбирает исходник…" : "Ждём подтверждения сервера…"}</p> : null}
    {stale || error ? <p role="alert" className="mt-3 border-l-2 border-tone-warning pl-3 text-sm">{stale ? "Черновик изменился или недоступен. Закройте окно и проверьте актуальную версию." : error}</p> : null}
    <div className="mt-5 flex flex-wrap justify-end gap-2">
      <button type="button" className={button} disabled={pending && !proposing} onClick={close}>Отмена</button>
      <button type="button" className={action === "delete" ? button + " border-tone-danger" : primary}
        disabled={pending || stale || (proposing && !!result && !message.trim())} onClick={() => void submit()}>
        {action !== "reparse" ? labels[action] : result?.candidate_id ? "Заменить структуру" : result ? "Отправить ответ" : "Начать разбор"}
      </button>
    </div>
  </dialog>;
}
