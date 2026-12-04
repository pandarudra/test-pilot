"use client";

import { ListChecks, Play, Radar, RotateCw, Square } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, type Exploration, type Paged, type GenerateResult, isActive, type Project, type Run, type Settings } from "@/lib/api";
import { useJobStream, useQueries, useQuery } from "@/lib/store";
import { SiteTree } from "@/components/SiteTree";
import { Badge, Button, ErrorState, HorizonPanel, Loading, Notice, Progress, SectionTitle, TextLink, Window, when } from "@/components/ui";

export default function ProjectOverview() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const project = useQuery<Project>(`/api/projects/${id}`);
  // Only the newest few are shown here, so ask for only those (the full lists are on their own tabs).
  const EXPLORATIONS = `/api/projects/${id}/explorations?limit=1`;
  const explorations = useQuery<Paged<Exploration>>(EXPLORATIONS);
  const runs = useQuery<Paged<Run>>(`/api/projects/${id}/runs?limit=4`);
  const latestExploration = explorations.data?.items[0];
  const recentRuns = runs.data?.items ?? [];
  const settings = useQuery<Settings>("/api/settings");

  const latestId = latestExploration?.id ?? null;
  const exp = useQuery<Exploration>(latestId ? `/api/explorations/${latestId}` : null).data ?? latestExploration;
  const exploring = isActive(exp?.status);
  useJobStream("explorations", exploring ? latestId : null, () => useQueries.getState().invalidate(`/api/projects/${id}`));

  // The job can finish between our project fetch and our exploration fetch, so no stream ever
  // reports it. A finished exploration whose page count disagrees with the project means stale counts.
  const pagesFound = exp?.status === "completed" ? exp.pages_found : 0;
  const cachedPages = project.data?.pages;
  useEffect(() => {
    if (pagesFound > 0 && cachedPages !== undefined && cachedPages !== pagesFound) {
      useQueries.getState().invalidate(`/api/projects/${id}`, "/api/dashboard");
    }
  }, [pagesFound, cachedPages, id]);

  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [gen, setGen] = useState<GenerateResult | null>(null);
  const [useAi, setUseAi] = useState(false);

  async function act(name: string, fn: () => Promise<void>) {
    setBusy(name);
    setActionError(null);
    try {
      await fn();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const explore = () =>
    act("explore", async () => {
      const started = await api<Exploration>(`/api/projects/${id}/explorations`, { method: "POST" });
      // Show the queued job at once; the stream takes over from here.
      useQueries.getState().setData<Paged<Exploration>>(EXPLORATIONS, (prev) => ({ items: [started], total: (prev?.total ?? 0) + 1, limit: 1, offset: 0 }));
    });
  const cancel = () => act("cancel", async () => void (await api(`/api/explorations/${exp!.id}/cancel`, { method: "POST" })));
  const generate = () =>
    act("generate", async () => {
      setGen(await api<GenerateResult>(`/api/projects/${id}/test-cases/generate`, { method: "POST", json: { use_ai: useAi } }));
      useQueries.getState().invalidate(`/api/projects/${id}`, "/api/dashboard");
    });
  const run = () =>
    act("run", async () => {
      const r = await api<Run>(`/api/projects/${id}/runs`, { method: "POST", json: {} });
      useQueries.getState().setData<Run>(`/api/runs/${r.id}`, () => r);
      router.push(`/runs/${r.id}`);
    });

  if (project.error) return null; // the project header above already shows this error
  if (!project.data) return <Loading />;
  const p = project.data;
  const lastRun = recentRuns[0];
  const runActive = isActive(lastRun?.status);

  return (
    <div className="space-y-16">
      {actionError && <ErrorState message={actionError} />}

      <HorizonPanel seed={exploring ? 11 : exp?.status === "failed" ? 3 : 7} glow={exploring ? 0.8 : 0.55}>
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div className="max-w-xl">
            <p className="caption text-white/80">01 · Explore</p>
            <h2 className="mt-5 text-[clamp(21px,2.2vw,28px)] leading-[1.08] font-[300] tracking-[-0.04em]">
              {exploring ? "Exploring the website…" : exp ? `${exp.pages_found} page${exp.pages_found === 1 ? "" : "s"} discovered` : "Map the website first"}
            </h2>
            <p className="mt-4 flex flex-wrap items-center gap-2 text-[14px] text-white/90">
              {exp ? (
                <>
                  Exploration {exp.id} <Badge onDark value={exp.status} /> {when(exp.created_at)}
                </>
              ) : (
                "A real browser walks the site and records pages, links, forms, buttons and the accessibility tree."
              )}
            </p>
            <p className="mt-3 text-[13px] text-white/90"><TextLink href={`/projects/${id}/login`}>Pages behind a sign-in? Log in first</TextLink></p>
          </div>
          {exploring ? (
            <Button variant="onDarkQuiet" onClick={cancel} disabled={busy !== null}><Square className="size-4" strokeWidth={1.8} aria-hidden />Stop exploring</Button>
          ) : (
            <Button variant="onDark" onClick={explore} disabled={busy !== null}>{exp ? <RotateCw className="size-4" strokeWidth={1.8} aria-hidden /> : <Radar className="size-4" strokeWidth={1.8} aria-hidden />}{busy === "explore" ? "Starting…" : exp ? "Explore again" : "Start exploring"}</Button>
          )}
        </div>
        {exp && (exploring || exp.log.length > 0) && (
          <div className="mt-10 space-y-5">
            {exploring && <Progress onDark value={exp.progress} label="Exploration progress" />}
            {exp.error && <Notice color="pink">{exp.error}</Notice>}
            <SiteTree explorationId={exp.id} found={exp.pages_found} running={exploring} />
            <LiveLog lines={exp.log} title={`exploration_${exp.id}.log`} />
          </div>
        )}
      </HorizonPanel>

      <div className="grid gap-x-16 gap-y-16 md:grid-cols-2">
        <section>
          <SectionTitle label="02 · Plan" aside={p.test_cases > 0 && <TextLink href={`/projects/${id}/tests`}>Review tests</TextLink>}>
            {p.test_cases} test case{p.test_cases === 1 ? "" : "s"}
          </SectionTitle>
          <p className="quiet text-[14px]">
            Rules cover links, forms, validation, buttons, phone and tablet layouts, and accessibility. AI adds user journeys and edge cases, and every step it proposes is checked against an allowlist before it can run.
          </p>
          <label className={`mt-5 flex items-center gap-3 text-[14px] ${settings.data?.llm_enabled ? "cursor-pointer" : "opacity-60"}`}>
            <input type="checkbox" className="size-5 accent-signal" checked={useAi} disabled={!settings.data?.llm_enabled} onChange={(e) => setUseAi(e.target.checked)} />
            <span>
              Add AI-planned tests
              {settings.data && !settings.data.llm_enabled && <span className="text-ink-soft"> (no model configured, see Settings)</span>}
            </span>
          </label>
          <Button className="mt-6" variant={p.test_cases ? "secondary" : "primary"} onClick={generate} disabled={busy !== null || !p.pages}>
            <ListChecks className="size-4" strokeWidth={1.8} aria-hidden />
            {busy === "generate" ? (useAi ? "Planning with AI…" : "Generating…") : p.test_cases ? "Regenerate tests" : "Generate tests"}
          </Button>
          {!p.pages && <p className="quiet mt-3">Explore the site first.</p>}
          {gen && (
            <div className="mt-5">
              <Notice color={gen.ai_error ? "cream" : "mint"}>
                Created {gen.created}: {gen.rule_based} from rules, {gen.ai_generated} from AI
                {gen.ai_rejected > 0 && `, ${gen.ai_rejected} AI test${gen.ai_rejected === 1 ? "" : "s"} rejected by validation`}.
                {gen.ai_error && <span className="mt-1 block">AI: {gen.ai_error}</span>}
              </Notice>
            </div>
          )}
        </section>

        <section>
          <SectionTitle label="03 · Verify" aside={p.runs > 0 && <TextLink href={`/projects/${id}/runs`}>All runs</TextLink>}>
            {p.runs} run{p.runs === 1 ? "" : "s"}, {p.open_bugs} open bug{p.open_bugs === 1 ? "" : "s"}
          </SectionTitle>
          <p className="quiet text-[14px]">Runs every enabled test in an isolated browser. A test passes only when its checks pass in the browser.</p>
          <div className="mt-6 flex flex-wrap items-center gap-4">
            <Button onClick={run} disabled={busy !== null || !p.test_cases || runActive}><Play className="size-4" strokeWidth={1.8} aria-hidden />{busy === "run" ? "Starting…" : "Run tests"}</Button>
            {runActive && <TextLink href={`/runs/${lastRun!.id}`}>Watch run {lastRun!.id}</TextLink>}
          </div>
          {recentRuns.length > 0 && (
            <ul className="mt-6 border-t border-hairline">
              {recentRuns.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-3 border-b border-hairline-soft py-4 text-[14px]">
                  <TextLink href={`/runs/${r.id}`}>Run {r.id}</TextLink>
                  <span className="tabular-nums">{r.passed}/{r.total} passed</span>
                  <Badge value={r.status} />
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

export function LiveLog({ lines, title = "log" }: { lines: string[]; title?: string }) {
  const ref = useRef<HTMLPreElement>(null);
  useEffect(() => {
    ref.current?.scrollTo({ top: ref.current.scrollHeight });
  }, [lines.length]);
  return (
    <Window title={title}>
      <pre ref={ref} aria-live="polite" className="max-h-60 overflow-auto p-4 font-mono text-[11px] leading-[1.7] whitespace-pre-wrap text-terminal-ink wrap-break-word">
        {lines.slice(-80).join("\n") || "Waiting for the browser…"}
      </pre>
    </Window>
  );
}
