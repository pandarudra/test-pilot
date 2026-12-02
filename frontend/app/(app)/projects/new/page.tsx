"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Project } from "@/lib/api";
import { useQueries } from "@/lib/store";
import { Button, ButtonLink, ErrorState, PageHeader, Stage, inputCls } from "@/components/ui";

export default function NewProjectPage() {
  const router = useRouter();
  const [form, setForm] = useState({ name: "", base_url: "", description: "", authorized: false });
  const [explore, setExplore] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const p = await api<Project>("/api/projects", { method: "POST", json: form });
      if (explore) await api(`/api/projects/${p.id}/explorations`, { method: "POST" });
      useQueries.getState().invalidate("/api/projects", "/api/dashboard");
      router.push(`/projects/${p.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader label="New project" title="Point it at a website" lead="TestPilot stays on that domain and inside the crawl limits." />
      <div className="grid gap-14 lg:grid-cols-[minmax(0,540px)_1fr]">
        <form onSubmit={submit} className="space-y-7">
          <label className="block">
            <span className="mb-2 block text-[14px] font-[500]">Name</span>
            <input required className={inputCls} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Marketing site" />
          </label>
          <label className="block">
            <span className="mb-2 block text-[14px] font-[500]">Website URL</span>
            <input
              required
              type="url"
              inputMode="url"
              className={inputCls}
              value={form.base_url}
              onChange={(e) => setForm({ ...form, base_url: e.target.value })}
              placeholder="https://staging.example.com"
            />
            <span className="quiet mt-2 block">A staging copy is safest: tests click buttons and fill in forms.</span>
          </label>
          <label className="block">
            <span className="mb-2 block text-[14px] font-[500]">
              Description <span className="font-[400] text-ink-soft">(optional)</span>
            </span>
            <textarea rows={3} className={inputCls} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
          </label>
          <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-hairline p-5 transition-colors has-checked:border-ink">
            <input type="checkbox" required className="mt-0.5 size-5 accent-signal" checked={form.authorized} onChange={(e) => setForm({ ...form, authorized: e.target.checked })} />
            <span className="text-[14px]">
              <span className="font-[500]">I own this website or have permission to test it.</span>
              <span className="quiet mt-1 block">TestPilot will load pages, click links and buttons, and fill in forms.</span>
            </span>
          </label>
          <label className="flex cursor-pointer items-center gap-3 text-[14px]">
            <input type="checkbox" className="size-5 accent-signal" checked={explore} onChange={(e) => setExplore(e.target.checked)} />
            Start exploring as soon as it is created
          </label>
          {error && <ErrorState message={error} />}
          <div className="flex gap-2 pt-2">
            <Button type="submit" disabled={busy}>{busy ? "Creating…" : "Create project"}</Button>
            <ButtonLink href="/projects" variant="ghost">Cancel</ButtonLink>
          </div>
        </form>

        <Stage className="h-fit">
          <div className="p-8 sm:p-10">
            <p className="caption text-[#8c8c89]">What happens next</p>
            <ol className="mt-8 space-y-0">
              {[
                ["Explore", "An isolated browser maps pages, links, forms, buttons and the accessibility tree."],
                ["Plan", "Tests are generated from what it found, with AI-planned journeys if you turn them on."],
                ["Run", "Every failed check becomes a bug with a screenshot, console and network logs, and steps to reproduce."],
              ].map(([t, b], i) => (
                <li key={t} className="grid grid-cols-[2.5rem_1fr] border-t border-white/12 py-5 first:border-t-0 first:pt-0">
                  <span className="font-mono text-[11px] leading-7 text-[#3fd9b8]">{String(i + 1).padStart(2, "0")}</span>
                  <span>
                    <span className="block text-[15px] font-[400] tracking-[-0.02em]">{t}</span>
                    <span className="mt-1 block text-[13px] leading-[1.6] text-[#a8a8a5]">{b}</span>
                  </span>
                </li>
              ))}
            </ol>
            <p className="mt-6 border-t border-white/12 pt-5 text-[12px] text-[#a8a8a5]">Localhost and private network addresses are refused unless the server allows them.</p>
          </div>
        </Stage>
      </div>
    </>
  );
}
