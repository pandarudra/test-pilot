"use client";

import { Code, FileSpreadsheet } from "lucide-react";
import { useState } from "react";
import { API_URL } from "@/lib/api";
import { useUI } from "@/lib/store";
import { A, Button, Pre } from "@/components/ui";

/** The Excel test sheet and the Playwright file of a project or a run (`base` is its API path). */
export function ExportButtons({ base }: { base: string }) {
  return (
    <>
      <A href={`${API_URL}${base}/report.xlsx`}><FileSpreadsheet className="size-4" strokeWidth={1.8} aria-hidden />Excel test sheet</A>
      <A href={`${API_URL}${base}/report.spec.ts`}><Code className="size-4" strokeWidth={1.8} aria-hidden />Playwright file</A>
    </>
  );
}

/** One test case as Playwright code: shown on request, with a copy button. */
export function PlaywrightCode({ testCaseId }: { testCaseId: number }) {
  const [code, setCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    try {
      const res = await fetch(`${API_URL}/api/test-cases/${testCaseId}/playwright`);
      if (!res.ok) throw new Error(res.status === 404 ? "This test case no longer exists (tests were regenerated)." : "Could not load the code.");
      setCode(await res.text());
    } catch (e) {
      useUI.getState().toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(code!);
      useUI.getState().toast("Playwright code copied", "info");
    } catch {
      useUI.getState().toast("The browser refused to copy. Select the code and copy it by hand.");
    }
  }

  if (code === null)
    return <Button variant="secondary" onClick={load} disabled={busy}><Code className="size-4" strokeWidth={1.8} aria-hidden />{busy ? "Loading…" : "Playwright code"}</Button>;
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <Button onClick={copy}>Copy code</Button>
        <Button variant="ghost" onClick={() => setCode(null)}>Hide</Button>
      </div>
      <Pre>{code}</Pre>
    </div>
  );
}
