"use client";

import { Check, EyeOff, RotateCcw } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";
import { api, type Bug, evidence, type Settings } from "@/lib/api";
import { answerBug, setBugStatus } from "@/lib/actions";
import { useQueries, useQuery, useUI } from "@/lib/store";
import { Badge, Button, Caption, ErrorState, Loading, PageHeader, Pre, SectionTitle, Stage, TextLink, Window, when } from "@/components/ui";

export default function BugDetail() {
  const { id } = useParams<{ id: string }>();
  const { data: bug, error, reload } = useQuery<Bug>(`/api/bugs/${id}`);
  const settings = useQuery<Settings>("/api/settings");
  const [analysing, setAnalysing] = useState(false);

  async function analyse() {
    setAnalysing(true);
    try {
      const updated = await api<Bug>(`/api/bugs/${id}/analyze`, { method: "POST" });
      useQueries.getState().setData<Bug>(`/api/bugs/${id}`, () => updated);
    } catch (e) {
      useUI.getState().toast(`AI analysis failed: ${(e as Error).message}`);
    } finally {
      setAnalysing(false);
    }
  }

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!bug) return <Loading />;
  const shot = evidence(bug.screenshot_url);
  const ai = bug.ai_analysis;

  return (
    <>
      <PageHeader compact kicker={<TextLink href={`/projects/${bug.project_id}/bugs`}>Project bugs</TextLink>} title={bug.title}>
        {bug.status === "needs_review" ? (
          <Button variant="ghost" onClick={() => setBugStatus(bug, "ignored")}><Check className="size-4" strokeWidth={1.8} aria-hidden />Works as intended</Button>
        ) : bug.status === "open" ? (
          <>
            <Button onClick={() => setBugStatus(bug, "resolved")}><Check className="size-4" strokeWidth={1.8} aria-hidden />Mark resolved</Button>
            <Button variant="ghost" onClick={() => setBugStatus(bug, "ignored")}><EyeOff className="size-4" strokeWidth={1.8} aria-hidden />Ignore</Button>
          </>
        ) : (
          <Button variant="secondary" onClick={() => setBugStatus(bug, "open")}><RotateCcw className="size-4" strokeWidth={1.8} aria-hidden />Reopen</Button>
        )}
      </PageHeader>
      <p className="-mt-6 mb-12 flex flex-wrap items-center gap-2 text-[14px]">
        <Badge value={bug.severity} />
        <Badge value={bug.category} />
        <Badge value={bug.status} />
        <Badge value={bug.classification} />
        {bug.confidence !== null && <span className="font-[320]" title="From how often the failure reproduced, not from the AI">{Math.round(bug.confidence * 100)}% confidence</span>}
        <span className="ml-1 font-[320]">
          Bug #{bug.id}
          {bug.test_key && ` from ${bug.test_key}`} · seen {bug.occurrences} time{bug.occurrences === 1 ? "" : "s"} · first {when(bug.first_seen)}
        </span>
        {bug.run_id && <TextLink href={`/runs/${bug.run_id}`} className="ml-1">Latest run</TextLink>}
      </p>

      <div className="grid gap-x-12 gap-y-14 lg:grid-cols-[minmax(0,1fr)_400px]">
        <div className="space-y-12">
          {bug.status === "needs_review" && <AnswerPanel bug={bug} />}
          {bug.status !== "needs_review" && bug.expected_behavior && (
            <section>
              <SectionTitle label="Your answer">What it should do</SectionTitle>
              <p className="text-[15px] leading-[1.5]">{bug.expected_behavior}</p>
            </section>
          )}
          <section>
            <SectionTitle label="Finding">{bug.status === "needs_review" ? "What TestPilot saw" : "What failed"}</SectionTitle>
            <p className="text-[17px] leading-[1.45] font-[300] tracking-[-0.02em]">{bug.description}</p>
            {bug.failed_step && <p className="mt-3 text-[14px]"><span className="font-[540]">Check:</span> {bug.failed_step}</p>}
            <a href={bug.affected_url} target="_blank" rel="noreferrer" className="mt-2 block text-[14px] break-all underline decoration-hairline underline-offset-4 hover:decoration-ink">
              {bug.affected_url}
            </a>
          </section>
          <section>
            <SectionTitle label="Reproduce">Steps to reproduce</SectionTitle>
            <ol className="space-y-3">
              {bug.reproduction_steps.map((s, i) => (
                <li key={i} className="grid grid-cols-[2rem_1fr] text-[14px]">
                  <span className="font-mono text-[12px] leading-6 tabular-nums">{String(i + 1).padStart(2, "0")}</span>
                  <span className={i === bug.reproduction_steps.length - 1 ? "font-[540]" : ""}>{s}</span>
                </li>
              ))}
            </ol>
          </section>
          {bug.console_logs.length > 0 && <section><Caption className="mb-3 text-ink-soft">Console</Caption><Pre>{bug.console_logs.join("\n")}</Pre></section>}
          {bug.network_logs.length > 0 && (
            <section><Caption className="mb-3 text-ink-soft">Failed requests</Caption><Pre>{bug.network_logs.map((n) => `${n.method} ${n.url}  ${n.status ?? n.failure}`).join("\n")}</Pre></section>
          )}
        </div>

        <aside className="space-y-12">
          <Stage>
            <div className="p-7 sm:p-8">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="caption text-[#8c8c89]">AI analysis</p>
                {settings.data?.llm_enabled && (
                  <Button variant="secondary" className="min-h-9 px-4 text-[12px] text-terminal-ink ring-white/25 hover:bg-white/10" onClick={analyse} disabled={analysing}>
                    {analysing ? "Analysing…" : ai ? "Run again" : "Analyse"}
                  </Button>
                )}
              </div>
              {!ai && (
                <p className="mt-6 text-[14px] leading-[1.6] text-[#a8a8a5]">
                  {settings.data?.llm_enabled ? "Not analysed yet." : "No model configured. Add one in backend/.env to get an explanation and fix suggestions."}
                </p>
              )}
              {ai && (
                <div className="mt-6 space-y-6 text-[13px] leading-[1.6]">
                  <p className="text-[16px] leading-[1.4] font-[300] tracking-[-0.02em]">{ai.summary}</p>
                  <p className="flex flex-wrap gap-1.5">
                    <Badge onDark value={`${ai.confidence} confidence`} className="bg-white/10" />
                    <Badge onDark value={ai.failure_type} className="bg-white/10" />
                  </p>
                  <AiList title="Confirmed by the evidence" items={ai.confirmed_facts} />
                  <AiList title="Possible causes (not confirmed)" items={ai.hypotheses} />
                  <AiList title="Suggested fixes" items={ai.suggested_fixes} />
                  <p className="border-t border-white/12 pt-4 text-[11px] text-[#8c8c89]">
                    {ai.model}, {when(ai.generated_at)}. Advice only: pass and fail come from the browser checks.
                  </p>
                </div>
              )}
            </div>
          </Stage>
          <section>
            <Caption className="mb-3 text-ink-soft">Screenshot at failure</Caption>
            {shot ? (
              <a href={shot} target="_blank" rel="noreferrer" className="block">
                <Window title={new URL(bug.affected_url).pathname || "/"}>
                  {/* eslint-disable-next-line @next/next/no-img-element -- evidence is served by the API */}
                  <img src={shot} alt="Screenshot at failure" className="w-full bg-white" />
                </Window>
              </a>
            ) : (
              <p className="quiet">No screenshot captured.</p>
            )}
          </section>
        </aside>
      </div>
    </>
  );
}

function AiList({ title, items }: { title: string; items?: string[] }) {
  if (!items?.length) return null;
  return (
    <div>
      <h3 className="caption mb-2 text-[#8c8c89]">{title}</h3>
      <ul className="mt-1.5 list-disc space-y-1 pl-5">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  );
}

/** A needs-review item is a question, not a verdict: the engine cannot tell whether the site is wrong. */
function AnswerPanel({ bug }: { bug: Bug }) {
  const [text, setText] = useState(bug.expected_behavior ?? "");
  const [saving, setSaving] = useState(false);
  async function save() {
    setSaving(true);
    await answerBug(bug, text);
    setSaving(false);
  }
  return (
    <section className="rounded-xl bg-block-lilac p-6 sm:p-8">
      <p className="caption mb-3">Needs your answer</p>
      <h2 className="text-[20px] leading-[1.25] font-[540] tracking-[-0.02em]">What should this do?</h2>
      {bug.proposal && (
        <p className="mt-3 text-[15px] leading-[1.5]">
          <span className="font-[540]">Proposed behavior:</span> {bug.proposal}
        </p>
      )}
      <label className="mt-5 block text-[13px] font-[540]" htmlFor="expected">
        Describe the behavior you expect (or edit the proposal)
      </label>
      <textarea
        id="expected"
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={3}
        maxLength={2000}
        placeholder={bug.proposal ?? "e.g. Add the item to the cart and show a confirmation"}
        className="mt-2 w-full rounded-lg bg-canvas p-3 text-[14px] ring-1 ring-hairline ring-inset focus:ring-ink focus:outline-none"
      />
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={save} disabled={saving || !text.trim()}>{saving ? "Saving…" : "Save: this is a bug"}</Button>
        <Button variant="secondary" onClick={() => setText(bug.proposal ?? "")} disabled={!bug.proposal}>Use the proposal</Button>
      </div>
      <p className="quiet mt-3">Saving turns it into an open bug with your description. If it is meant to behave this way, use &ldquo;Works as intended&rdquo; above.</p>
    </section>
  );
}
