"use client";

import { useRef, useState } from "react";
import { swimError, swimPost } from "@/lib/swim-api";
import type { SwimImportDraftResponse, SwimImportPatchRequest, SwimSourceSpan } from "@/lib/types";
import { TextField } from "./EditorFields";
import { button, panel, primary } from "./styles";

function SourceExcerpt({ source, span }: { source: string[]; span: SwimSourceSpan }) {
  const context = 90;
  const start = Math.max(0, span.start - context);
  const end = Math.min(source.length, span.end + context);
  const leading = source.slice(start, span.start);
  const trailing = source.slice(span.end, end);
  const previousBreak = leading.lastIndexOf("\n");
  const nextBreak = trailing.indexOf("\n");
  return <blockquote className="whitespace-pre-wrap break-words text-sm text-ink">
    {start > 0 && previousBreak === -1 ? "…" : null}
    {leading.slice(previousBreak + 1).join("")}
    <mark className="rounded bg-tone-warning/20 text-ink">{source.slice(span.start, span.end).join("")}</mark>
    {trailing.slice(0, nextBreak === -1 ? trailing.length : nextBreak).join("")}
    {end < source.length && nextBreak === -1 ? "…" : null}
  </blockquote>;
}

export function SourceCoverage({ draft, busy, onStart, onWritten, onEnd }: {
  draft: SwimImportDraftResponse; busy: boolean; onStart: () => void;
  onWritten: () => Promise<void>; onEnd: () => void;
}) {
  const [selected, setSelected] = useState<SwimSourceSpan | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const command = useRef<{ key: string; request: SwimImportPatchRequest } | null>(null);
  const source = Array.from(draft.source_text);
  async function acknowledge() {
    if (!selected || !reason.trim() || busy) return;
    const key = JSON.stringify({ revision: draft.revision, selected, reason });
    if (command.current?.key !== key) command.current = { key, request: {
      expected_revision: draft.revision, request_id: crypto.randomUUID(),
      operation: { op: "acknowledge_source", span: selected, reason },
    } };
    onStart(); setError("");
    try {
      await swimPost<SwimImportDraftResponse>(`/api/swim-imports/${encodeURIComponent(draft.import_id)}/patch`, command.current.request);
      await onWritten(); setSelected(null); setReason("");
    } catch (cause) { setError(swimError(cause)); }
    finally { onEnd(); }
  }
  return <>
    {draft.summary?.source_gaps.length ? <section className={panel} aria-label="Несопоставленные фрагменты">
      <h2 className="text-lg font-semibold text-ink">Сверьте с исходником</h2>
      <p className="mt-2 text-sm text-ink-soft">Выделенное не привязано к шагам. Сверьте всю строку и при необходимости уточните её у Коуча или измените шаг. Пояснение можно подтвердить отдельно.</p>
      <ul className="mt-3 space-y-3">{draft.summary.source_gaps.map((span, index) => {
        // Display an exact retained receipt; do not derive merged coverage/readiness here.
        const acknowledged = draft.acknowledgements.find(ack => ack.span.start === span.start && ack.span.end === span.end);
        return <li className="rounded-lg bg-surface-muted p-3" key={`${span.start}/${span.end}`}>
        <SourceExcerpt source={source} span={span} />
        {acknowledged ? <p className="mt-2 text-sm text-ink">Подтверждено как пояснение: {acknowledged.reason}</p> : <button type="button" className={`${button} mt-2`} disabled={busy} onClick={() => { setSelected(span); setReason(""); }}>Это пояснение, а не задание</button>}
        {selected?.start === span.start && selected.end === span.end ? <form className="mt-3 space-y-2" aria-label={`Пояснение фрагмента ${index + 1}`} onSubmit={event => { event.preventDefault(); void acknowledge(); }}>
          <fieldset disabled={busy} className="space-y-2">
          <TextField label="Почему фрагмент не требует шага" value={reason} required multiline onChange={setReason} />
          <button type="submit" className={primary} disabled={busy || !reason.trim()}>Подтвердить пояснение</button>
          </fieldset>
        </form> : null}
      </li>; })}</ul>
      {error ? <p role="alert" className="mt-3 text-sm border-l-2 border-tone-warning pl-3 text-ink">{error}</p> : null}
    </section> : null}
    {draft.acknowledgements.length ? <details className={panel}><summary className="cursor-pointer text-sm text-ink focus:ring-2 focus:ring-accent">Подтверждённые пояснения ({draft.acknowledgements.length})</summary><ul className="mt-3 space-y-3">{draft.acknowledgements.map((ack, index) => <li key={index}><blockquote className="whitespace-pre-wrap break-words text-sm text-ink-soft">{source.slice(ack.span.start, ack.span.end).join("")}</blockquote><p className="mt-1 text-sm text-ink">{ack.reason}</p></li>)}</ul></details> : null}
  </>;
}
