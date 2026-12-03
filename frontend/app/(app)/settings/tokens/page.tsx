"use client";

import { Check, Copy, KeyRound, RotateCw, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { api, type Paged, type Project, type Token, type TokenCreated } from "@/lib/api";
import { useQueries, useQuery, useUI } from "@/lib/store";
import { Badge, Button, Empty, ErrorState, Loading, Notice, PageHeader, SectionTitle, Table, TextLink, cx, inputCls, when } from "@/components/ui";

const PRESETS: { label: string; note: string; scopes: string[] }[] = [
  { label: "CI runner", note: "Start runs, wait for them, download reports", scopes: ["runs:read", "runs:write", "reports:read"] },
  { label: "Read only", note: "Look at everything, change nothing", scopes: ["projects:read", "tests:read", "runs:read", "bugs:read", "reports:read"] },
];
const EXPIRY: { label: string; days: number | null }[] = [
  { label: "30 days", days: 30 },
  { label: "90 days (recommended)", days: 90 },
  { label: "1 year", days: 365 },
  { label: "Never expires (not recommended)", days: null },
];
const GRACE = [
  { label: "Revoke the old token now", hours: 0 },
  { label: "Keep it working for 1 hour", hours: 1 },
  { label: "Keep it working for 24 hours", hours: 24 },
  { label: "Keep it working for 3 days", hours: 72 },
];

/** The secret, once. It lives only in this component's state: closing the panel or leaving the page drops it. */
function SecretPanel({ secret, title, onDone }: { secret: TokenCreated; title: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  const toast = useUI((s) => s.toast);
  async function copy() {
    try {
      await navigator.clipboard.writeText(secret.token);
      setCopied(true);
    } catch {
      toast("Could not copy automatically. Select the token and copy it by hand.");
    }
  }
  return (
    <section aria-labelledby="secret-title" className="rounded-xl border border-ink bg-block-lime p-6 sm:p-8" data-testid="secret-panel">
      <div className="flex items-start gap-3">
        <ShieldAlert className="mt-0.5 size-5 shrink-0" strokeWidth={1.8} aria-hidden />
        <div className="min-w-0">
          <h2 id="secret-title" className="text-[17px] font-[500] tracking-[-0.02em]">{title}</h2>
          <p className="mt-1 text-[14px]">
            <strong className="font-[600]">This is the only time the token is shown.</strong> TestPilot stores a one-way hash, so nobody, including you, can look it up later. Put it in your CI system&rsquo;s secret store now. If you lose it, rotate or replace it.
          </p>
        </div>
      </div>
      <div className="mt-5 flex flex-wrap items-stretch gap-2">
        <input readOnly aria-label="New API token" value={secret.token} onFocus={(e) => e.currentTarget.select()} className={cx(inputCls, "min-w-0 flex-1 font-mono text-[13px]")} />
        <Button variant="secondary" onClick={copy} aria-live="polite">
          {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <p className="mt-3 text-[13px]">
        <strong className="font-[500]">{secret.name}</strong> · {secret.scopes.length} scope{secret.scopes.length === 1 ? "" : "s"} · {secret.project_name ? `only ${secret.project_name}` : "all your projects"} ·{" "}
        {secret.expires_at ? `expires ${when(secret.expires_at)}` : "never expires"}
      </p>
      <div className="mt-6">
        <Button onClick={onDone}>I have stored it safely</Button>
      </div>
    </section>
  );
}

function CreateForm({ onCreated }: { onCreated: (t: TokenCreated) => void }) {
  const scopes = useQuery<Record<string, string>>("/api/tokens/scopes");
  const projects = useQuery<Paged<Project>>("/api/projects?limit=100");
  const [name, setName] = useState("");
  const [project, setProject] = useState("");
  const [days, setDays] = useState<number | null>(90);
  const [picked, setPicked] = useState<string[]>(PRESETS[0].scopes);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const t = await api<TokenCreated>("/api/tokens", { method: "POST", json: { name, scopes: picked, project_id: project || null, expires_in_days: days } });
      useQueries.getState().invalidate("/api/tokens");
      setName("");
      onCreated(t);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const toggle = (s: string) => setPicked((p) => (p.includes(s) ? p.filter((x) => x !== s) : [...p, s]));

  return (
    <form onSubmit={submit} className="space-y-7">
      <div className="grid gap-6 sm:grid-cols-2">
        <label className="block">
          <span className="mb-2 block text-[14px] font-[500]">Name</span>
          <input required maxLength={100} className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="GitHub Actions, main branch" />
          <span className="quiet mt-2 block">So you can tell tokens apart when one has to be revoked.</span>
        </label>
        <label className="block">
          <span className="mb-2 block text-[14px] font-[500]">Project</span>
          <select className={inputCls} value={project} onChange={(e) => setProject(e.target.value)}>
            <option value="">All my projects</option>
            {projects.data?.items.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <span className="quiet mt-2 block">A token limited to one project cannot see or touch any other.</span>
        </label>
      </div>

      <fieldset>
        <legend className="mb-2 text-[14px] font-[500]">Permissions</legend>
        <div className="mb-3 flex flex-wrap gap-2" role="group" aria-label="Permission presets">
          {PRESETS.map((p) => (
            <Button key={p.label} type="button" variant="secondary" onClick={() => setPicked(p.scopes)} title={p.note}>
              {p.label}
            </Button>
          ))}
        </div>
        {scopes.data ? (
          <ul className="grid gap-px overflow-hidden rounded-lg border border-hairline bg-hairline sm:grid-cols-2">
            {Object.entries(scopes.data).map(([s, why]) => (
              <li key={s} className="bg-panel">
                <label className="flex min-h-11 cursor-pointer items-start gap-3 p-4 has-checked:bg-surface-soft">
                  <input type="checkbox" className="mt-0.5 size-5 accent-signal" checked={picked.includes(s)} onChange={() => toggle(s)} />
                  <span className="text-[13px]">
                    <span className="block font-mono text-[12px] font-[500]">{s}</span>
                    <span className="quiet block">{why}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        ) : (
          <Loading />
        )}
        <p className="quiet mt-2">There is no administrator permission. A token can never manage tokens, change settings or delete a project.</p>
      </fieldset>

      <label className="block max-w-sm">
        <span className="mb-2 block text-[14px] font-[500]">Expires</span>
        <select className={inputCls} value={String(days)} onChange={(e) => setDays(e.target.value === "null" ? null : Number(e.target.value))}>
          {EXPIRY.map((x) => (
            <option key={x.label} value={String(x.days)}>{x.label}</option>
          ))}
        </select>
      </label>

      {error && <ErrorState message={error} />}
      <Button type="submit" disabled={busy || picked.length === 0 || !name.trim()}>
        <KeyRound className="size-4" aria-hidden />
        {busy ? "Creating…" : "Create token"}
      </Button>
      {picked.length === 0 && <p className="quiet">Choose at least one permission.</p>}
    </form>
  );
}

function Row({ t, onSecret }: { t: Token; onSecret: (s: TokenCreated, why: string) => void }) {
  const toast = useUI((s) => s.toast);
  const [mode, setMode] = useState<"idle" | "revoke" | "rotate">("idle");
  const [grace, setGrace] = useState(0);
  const [busy, setBusy] = useState(false);
  const active = t.status === "active";

  async function revoke() {
    setBusy(true);
    try {
      await api(`/api/tokens/${t.id}`, { method: "DELETE" });
      useQueries.getState().invalidate("/api/tokens");
      toast(`Revoked “${t.name}”. It stops working immediately.`);
    } catch (e) {
      toast(`Could not revoke: ${(e as Error).message}`);
    } finally {
      setBusy(false);
      setMode("idle");
    }
  }
  async function rotate() {
    setBusy(true);
    try {
      const fresh = await api<TokenCreated>(`/api/tokens/${t.id}/rotate`, { method: "POST", json: { grace_hours: grace } });
      useQueries.getState().invalidate("/api/tokens");
      onSecret(fresh, `Replacement for “${t.name}”`);
    } catch (e) {
      toast(`Could not rotate: ${(e as Error).message}`);
    } finally {
      setBusy(false);
      setMode("idle");
    }
  }

  return (
    <tr className={cx(!active && "opacity-70")}>
      <td>
        <div className="font-[540]">{t.name}</div>
        <div className="font-mono text-[11.5px] text-ink-soft" title="Only the start of the token is kept readable">{t.prefix}…</div>
        <div className="text-[11.5px] text-ink-soft">Created {when(t.created_at)}</div>
      </td>
      <td>
        <div className="flex max-w-[15rem] flex-wrap gap-1">
          {t.scopes.map((s) => (
            <span key={s} className="rounded-chip bg-surface-soft px-2 py-0.5 font-mono text-[11px]">{s}</span>
          ))}
        </div>
      </td>
      <td className="text-[13px]">{t.project_name ?? <span className="text-ink-soft">All projects</span>}</td>
      <td className="text-[13px] whitespace-nowrap">{t.expires_at ? when(t.expires_at) : <span className="text-ink-soft">Never</span>}</td>
      <td className="text-[13px] whitespace-nowrap">{t.last_used_at ? when(t.last_used_at) : <span className="text-ink-soft">Never used</span>}</td>
      <td><Badge value={t.status} /></td>
      <td className="min-w-[13rem]">
        {active && mode === "idle" && (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setMode("rotate")} aria-label={`Rotate ${t.name}`}>
              <RotateCw className="size-4" aria-hidden />Rotate
            </Button>
            <Button variant="secondary" onClick={() => setMode("revoke")} aria-label={`Revoke ${t.name}`}>Revoke</Button>
          </div>
        )}
        {active && mode === "revoke" && (
          <div role="group" aria-label={`Confirm revoking ${t.name}`} className="space-y-2">
            <p className="text-[13px]">Anything using this token stops working at once. This cannot be undone.</p>
            <div className="flex gap-2">
              <Button onClick={revoke} disabled={busy}>{busy ? "Revoking…" : "Yes, revoke"}</Button>
              <Button variant="ghost" onClick={() => setMode("idle")} disabled={busy}>Keep it</Button>
            </div>
          </div>
        )}
        {active && mode === "rotate" && (
          <div role="group" aria-label={`Rotate ${t.name}`} className="space-y-2">
            <select aria-label="What happens to the old token" className={inputCls} value={grace} onChange={(e) => setGrace(Number(e.target.value))}>
              {GRACE.map((g) => (
                <option key={g.hours} value={g.hours}>{g.label}</option>
              ))}
            </select>
            <div className="flex gap-2">
              <Button onClick={rotate} disabled={busy}>{busy ? "Rotating…" : "Create replacement"}</Button>
              <Button variant="ghost" onClick={() => setMode("idle")} disabled={busy}>Cancel</Button>
            </div>
          </div>
        )}
        {!active && <span className="text-[13px] text-ink-soft">{t.status === "revoked" ? `Revoked ${when(t.revoked_at)}` : "No longer works"}</span>}
      </td>
    </tr>
  );
}

export default function TokensPage() {
  const { data, error, reload } = useQuery<Token[]>("/api/tokens");
  const [secret, setSecret] = useState<{ token: TokenCreated; title: string } | null>(null);

  return (
    <>
      <PageHeader
        label="Settings"
        title="API tokens"
        lead={
          <>
            Let CI start test runs and download reports without a person signing in. See <TextLink href="/settings">Settings</TextLink> for the rest of the configuration.
          </>
        }
      />
      <div className="space-y-16">
        {secret && <SecretPanel secret={secret.token} title={secret.title} onDone={() => setSecret(null)} />}

        <section>
          <SectionTitle>Your tokens</SectionTitle>
          {error && <ErrorState message={error} onRetry={reload} />}
          {!data && !error && <Loading />}
          {data && data.length === 0 && (
            <Empty title="No tokens yet">Create one below, then add it to your CI system as a secret. The token is shown once.</Empty>
          )}
          {data && data.length > 0 && (
            <Table head={["Token", "Permissions", "Project", "Expires", "Last used", "Status", ""]} minWidth={820}>
              {data.map((t) => (
                <Row key={t.id} t={t} onSecret={(s, title) => setSecret({ token: s, title })} />
              ))}
            </Table>
          )}
        </section>

        <section>
          <SectionTitle>Create a token</SectionTitle>
          <div className="mb-8 max-w-[62ch]">
            <Notice>Treat a token like a password. Give it the fewest permissions and the shortest life that work, and limit it to one project where you can.</Notice>
          </div>
          <CreateForm onCreated={(t) => setSecret({ token: t, title: "Token created" })} />
        </section>
      </div>
    </>
  );
}
