"use client";

import { useParams } from "next/navigation";
import { Bars, Legend, RunColumns, SERIES, StackedRows } from "@/components/charts";
import { ExportButtons } from "@/components/Exports";
import type { Analytics as Data } from "@/lib/api";
import { useQuery } from "@/lib/store";
import { Empty, ErrorState, Loading, SectionTitle, Stat, Table, pct } from "@/components/ui";

export default function Analytics() {
  const { id } = useParams<{ id: string }>();
  const { data, error, reload } = useQuery<Data>(`/api/projects/${id}/analytics`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const t = data.totals;
  if (t.cases === 0) return <Empty title="Nothing to chart yet">Explore the site and generate tests on the Overview tab.</Empty>;
  const runs = data.runs.map((r) => ({
    id: r.id, cases: r.total, passed: r.passed, failed: r.failed, flaky: r.flaky, needs_review: r.needs_review, error: r.errored,
    not_run: Math.max(0, r.total - r.passed - r.failed - r.flaky - r.needs_review - r.errored), skipped: 0,
  }));

  return (
    <div className="space-y-16">
      <div className="flex flex-wrap gap-2"><ExportButtons base={`/api/projects/${id}`} /></div>

      <div className="grid grid-cols-2 gap-x-6 gap-y-10 md:grid-cols-3 lg:grid-cols-6">
        <Stat label="Test cases" value={t.cases} />
        <Stat label="Passed" value={t.passed} />
        <Stat label="Failed" value={t.failed} />
        <Stat label="Pass rate" value={pct(t.pass_rate)} note="Of passed and failed" />
        <Stat label="Open bugs" value={data.open_bugs} />
        <Stat label="Pages" value={data.pages} note={`${data.signed_in_pages} behind the login`} />
      </div>

      <section>
        <SectionTitle label="Sections" aside={<Legend />}>Latest result of every test, by part of the site</SectionTitle>
        <StackedRows rows={data.sections} />
      </section>

      <section>
        <SectionTitle label="Table">Section by section</SectionTitle>
        <Table head={["Section", "Cases", ...SERIES.map((s) => s.label), "Pass rate", "Open bugs"]} minWidth={760}>
          {data.sections.map((s) => (
            <tr key={s.name}>
              <td className="font-[500]">{s.name}</td>
              <td className="tabular-nums">{s.cases}</td>
              {SERIES.map((x) => <td key={x.key} className="tabular-nums">{x.of(s)}</td>)}
              <td className="tabular-nums">{pct(s.pass_rate)}</td>
              <td className="tabular-nums">{s.open_bugs}</td>
            </tr>
          ))}
        </Table>
      </section>

      <div className="grid gap-x-16 gap-y-16 lg:grid-cols-2">
        <section>
          <SectionTitle label="Kinds of test">Results by category</SectionTitle>
          <StackedRows rows={data.categories} />
        </section>
        <section>
          <SectionTitle label="Bugs">Open bugs by severity</SectionTitle>
          <Bars rows={Object.entries(data.severities).map(([name, value]) => ({ name, value }))} />
        </section>
      </div>

      <section>
        <SectionTitle label="History" aside={<Legend />}>The last {runs.length} finished run{runs.length === 1 ? "" : "s"}</SectionTitle>
        {runs.length ? <RunColumns runs={runs} /> : <p className="quiet">No finished run yet.</p>}
      </section>
    </div>
  );
}
