"use client";

import { API_URL, type Settings } from "@/lib/api";
import { useQuery } from "@/lib/store";
import { Badge, ButtonLink, ErrorState, Loading, Notice, PageHeader, SectionTitle, Table } from "@/components/ui";

function isolation({ mode, available, resource_limits, reason }: Settings["browser_isolation"]) {
  if (mode === "off") return "off: browsers are not isolated by the operating system";
  if (!available) return `${mode === "required" ? "required but unavailable, so no browser can start" : "unavailable: browsers run without it"} (${reason})`;
  return `on (${mode}): no network except the filtering proxy${resource_limits ? ", with memory, process and CPU caps" : ", but no resource caps on this host"}`;
}

export default function SettingsPage() {
  const { data: s, error, reload } = useQuery<Settings>("/api/settings");
  return (
    <>
      <PageHeader
        label="Configuration"
        title="Settings"
        lead={
          <>
            Read from <code className="font-mono text-[14px]">backend/.env</code>, so secrets never pass through the browser. Restart the API after changing them.
          </>
        }
      />
      {error && <ErrorState message={error} onRetry={reload} />}
      {!s && !error && <Loading />}
      {s && (
        <div className="space-y-16">
          <div className="grid gap-x-12 gap-y-14 md:grid-cols-2">
            <section>
              <SectionTitle aside={<Badge value={s.llm_enabled ? "passed" : "skipped"} />}>AI model</SectionTitle>
              {s.llm_enabled ? (
                <dl className="space-y-3 text-[14px]">
                  <div><dt className="font-[540]">Model</dt><dd>{s.llm_model}</dd></div>
                  <div><dt className="font-[540]">Endpoint</dt><dd className="break-all">{s.llm_base_url}</dd></div>
                  {s.llm_model_available === false && (
                    <div>
                      <dt className="font-[540]">This model is not available on the endpoint</dt>
                      <dd>
                        It was probably retired, so AI features will fail. Set <code>LLM_MODEL</code> to one of: {s.llm_models.slice(0, 12).join(", ")}.
                      </dd>
                    </div>
                  )}
                </dl>
              ) : (
                <Notice>
                  Set <code>LLM_BASE_URL</code>, <code>LLM_API_KEY</code> and <code>LLM_MODEL</code>. Any OpenAI-compatible endpoint works, such as Gemini or NVIDIA build.nvidia.com. Rule-based testing works without it.
                </Notice>
              )}
            </section>
            <section>
              <SectionTitle>Runtime</SectionTitle>
              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 text-[14px]">
                <dt className="font-[540]">API</dt><dd className="break-all">{API_URL}</dd>
                <dt className="font-[540]">Database</dt><dd>{s.database}</dd>
                <dt className="font-[540]">Default engine</dt><dd>{s.browser_engine}</dd>
                <dt className="font-[540]">Crawl limit</dt><dd>{s.max_pages} pages, {s.max_depth} links deep</dd>
                <dt className="font-[540]">Parallel jobs</dt><dd>{s.max_concurrent_jobs}</dd>
                <dt className="font-[540]">Private addresses</dt><dd>{s.allow_private_targets ? "allowed (local development)" : "blocked"}</dd>
                <dt className="font-[540]">Browser isolation</dt><dd>{isolation(s.browser_isolation)}</dd>
              </dl>
            </section>
          </div>
          <section>
            <SectionTitle>API tokens</SectionTitle>
            <p className="quiet mb-5 max-w-[62ch]">Tokens let a CI system start runs and download JUnit and JSON reports. Each has its own permissions, project and expiry, and can be revoked at once.</p>
            <ButtonLink href="/settings/tokens" variant="secondary">Manage API tokens</ButtonLink>
          </section>
          <section>
            <SectionTitle>Browser engines</SectionTitle>
            <Table head={["Engine", "Tested", "Can do", "Use"]}>
              {Object.values(s.engines).map((e) => (
                <tr key={e.name}>
                  <td className="font-[540]">{e.name}</td>
                  <td><Badge value={e.verified ? "passed" : "untested"} /></td>
                  <td className="text-[13px]">{e.capabilities.join(", ")}</td>
                  <td className="text-[13px]">{e.notes}</td>
                </tr>
              ))}
            </Table>
          </section>
        </div>
      )}
    </>
  );
}
