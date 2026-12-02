"use client";

import { useParams } from "next/navigation";
import { evidence, type PageDetail as Page } from "@/lib/api";
import { useQuery } from "@/lib/store";
import { Badge, Caption, ErrorState, Loading, Pre, SectionTitle, TextLink, Window, when } from "@/components/ui";

export default function PageDetail() {
  const { id, pageId } = useParams<{ id: string; pageId: string }>();
  const { data: p, error, reload } = useQuery<Page>(`/api/pages/${pageId}`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!p) return <Loading />;
  const shot = evidence(p.screenshot_url);
  const fieldCount = p.forms.reduce((n, f) => n + f.fields.length, 0) + p.inputs.length;
  const observed = p.console_errors.length + p.failed_requests.length + p.a11y_violations.length;

  return (
    <div className="space-y-14">
      <div>
        <TextLink href={`/projects/${id}/pages`}>All pages</TextLink>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <h2 className="text-[clamp(21px,2.2vw,28px)] leading-[1.08] font-[300] tracking-[-0.04em] wrap-break-word">{p.title || "Untitled page"}</h2>
          <Badge value={p.page_type} />
          {p.http_status && <Badge value={p.http_status >= 400 ? "failed" : "passed"} className="tabular-nums" />}
        </div>
        <p className="mt-2 text-[14px]">
          <a href={p.url} target="_blank" rel="noreferrer" className="break-all underline decoration-hairline underline-offset-4 hover:decoration-ink">{p.url}</a>
          <span className="font-[320]"> · HTTP {p.http_status ?? "unknown"} · depth {p.depth} · found {when(p.discovered_at)}</span>
        </p>
      </div>

      <div className="grid gap-12 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <section>
          <SectionTitle label="Evidence">What the browser saw</SectionTitle>
          {shot ? (
            <Window title={new URL(p.url).host}>
              {/* eslint-disable-next-line @next/next/no-img-element -- evidence is served by the API, not Next */}
              <img src={shot} alt={`Screenshot of ${p.url}`} className="w-full bg-white" />
            </Window>
          ) : (
            <p className="quiet">No screenshot captured.</p>
          )}
        </section>
        <section>
          <SectionTitle label="Structure">Outline</SectionTitle>
          <ul className="space-y-1.5 text-[14px]">
            {p.headings.length ? (
              p.headings.map((h, i) => (
                <li key={i} style={{ paddingLeft: (h.level - 1) * 16 }} className={h.level === 1 ? "font-[540]" : h.level === 2 ? "font-normal" : "font-[320]"}>
                  {h.text}
                </li>
              ))
            ) : (
              <li className="quiet">No headings.</li>
            )}
          </ul>
          {p.navigation.length > 0 && (
            <p className="mt-6 text-[14px]">
              {p.navigation.length} navigation menu{p.navigation.length > 1 ? "s" : ""}:{" "}
              {p.navigation.map((n) => `${n.label || n.selector} (${n.items} items)`).join(", ")}
            </p>
          )}
        </section>
      </div>

      <section>
        <SectionTitle>{fieldCount} form field{fieldCount === 1 ? "" : "s"}</SectionTitle>
        {fieldCount === 0 && <p className="quiet">This page has no form fields.</p>}
        <div className="space-y-8">
          {p.forms.map((f, i) => (
            <div key={f.selector}>
              <p className="mb-3 text-[14px]">
                <span className="font-[540]">Form {i + 1}</span>
                <span className="font-[320]"> · {f.method.toUpperCase()} {f.action || "same page"} · submit button: {f.submit?.text || "none"}</span>
              </p>
              <ul className="grid gap-2 sm:grid-cols-2">{f.fields.map((fl) => <FieldRow key={fl.selector} f={fl} />)}</ul>
            </div>
          ))}
          {p.inputs.length > 0 && (
            <div>
              <p className="mb-3 text-[14px] font-[540]">Outside any form</p>
              <ul className="grid gap-2 sm:grid-cols-2">{p.inputs.map((fl) => <FieldRow key={fl.selector} f={fl} />)}</ul>
            </div>
          )}
        </div>
      </section>

      <div className="grid gap-12 lg:grid-cols-2">
        <section>
          <SectionTitle>{p.buttons.length} button{p.buttons.length === 1 ? "" : "s"}</SectionTitle>
          <ul className="space-y-2 text-[14px]">
            {p.buttons.map((b) => (
              <li key={b.selector}>
                <span className="font-[480]">{b.text || "Unlabelled"}</span>
                {b.disabled && <span className="font-[320]"> (disabled)</span>}
                <code className="ml-2 font-mono text-[11px] break-all">{b.selector}</code>
              </li>
            ))}
          </ul>
        </section>
        <section>
          <SectionTitle>{p.links.length} link{p.links.length === 1 ? "" : "s"}</SectionTitle>
          <ul className="max-h-80 space-y-2 overflow-auto text-[14px]">
            {p.links.map((l, i) => (
              <li key={i} className="truncate">
                <span className={l.in_nav ? "font-[540]" : "font-normal"}>{l.text || "No text"}</span> <span className="font-[320]">{l.href}</span>
              </li>
            ))}
          </ul>
          <p className="quiet mt-3">Bold links sit in a navigation menu.</p>
        </section>
      </div>

      {observed > 0 && (
        <section>
          <SectionTitle>Problems seen while exploring</SectionTitle>
          <div className="space-y-6">
            {p.console_errors.length > 0 && <div><Caption className="mb-2">Console</Caption><Pre>{p.console_errors.join("\n")}</Pre></div>}
            {p.failed_requests.length > 0 && (
              <div><Caption className="mb-2">Failed requests</Caption><Pre>{p.failed_requests.map((r) => `${r.method} ${r.url}  ${r.status ?? r.failure}`).join("\n")}</Pre></div>
            )}
            {p.a11y_violations.length > 0 && (
              <div>
                <Caption className="mb-3">Accessibility (axe-core)</Caption>
                <ul className="space-y-2 text-[14px]">
                  {p.a11y_violations.map((v) => (
                    <li key={v.id} className="flex flex-wrap items-center gap-2">
                      <Badge value={v.impact} />
                      <a href={v.help_url} target="_blank" rel="noreferrer" className="underline decoration-hairline underline-offset-4 hover:decoration-ink">{v.help}</a>
                      <span className="font-[320]">{v.nodes} element{v.nodes === 1 ? "" : "s"}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </section>
      )}

      <section>
        <SectionTitle>Accessibility tree</SectionTitle>
        <Pre>{p.accessibility_tree || "Empty"}</Pre>
      </section>
    </div>
  );
}

function FieldRow({ f }: { f: Page["inputs"][number] }) {
  return (
    <li className="rounded-md bg-surface-soft px-4 py-3 text-[14px]">
      <span className="font-[480]">{f.label || f.name || "Unlabelled"}</span>
      <span className="font-[320]">
        {" "}
        {f.type}
        {f.required && ", required"}
        {f.maxlength && `, max ${f.maxlength}`}
      </span>
      <code className="mt-1 block truncate font-mono text-[11px]">{f.selector}</code>
    </li>
  );
}
