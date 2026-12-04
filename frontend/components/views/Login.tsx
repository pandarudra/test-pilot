"use client";

import { LogIn, Save, Trash2, X } from "lucide-react";
import { useParams } from "next/navigation";
import { type FormEvent, type MouseEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, API_URL, type LoginStatus } from "@/lib/api";
import { useQueries, useQuery } from "@/lib/store";
import { Button, ErrorState, Loading, Notice, SectionTitle, Window, inputCls, when } from "@/components/ui";

type Action = { type: "click"; x: number; y: number } | { type: "type"; text: string } | { type: "press"; key: string } | { type: "scroll"; dy: number } | { type: "goto"; text: string };

export default function Login() {
  const { id } = useParams<{ id: string }>();
  const key = `/api/projects/${id}/login`;
  const { data, error, reload } = useQuery<LoginStatus>(key);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [startUrl, setStartUrl] = useState("");

  const call = useCallback(async (path: string, method: string, json?: unknown) => {
    setBusy(true);
    setProblem(null);
    try {
      const next = await api<LoginStatus>(key + path, { method, json });
      useQueries.getState().setData<LoginStatus>(key, () => next);
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [key]);

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <Loading />;

  return (
    <div className="space-y-10">
      <section className="max-w-[70ch]">
        <SectionTitle label="Pages behind a sign-in">{data.saved ? "A login is saved" : "Log in once, and TestPilot tests what is behind it"}</SectionTitle>
        <p className="quiet text-[14px]">
          You sign in to your site in a browser that TestPilot runs. Your password goes straight to your site and is not kept; the cookies the site hands back are saved encrypted and used to explore and test the signed-in pages.
        </p>
        <p className="quiet mt-3 text-[14px]">
          Use a test account where you can. To protect a real one, TestPilot only follows links and navigation behind the sign-in, and generates form and button tests switched off until you enable them.
        </p>
        {data.saved && <div className="mt-5"><Notice color="mint">Saved {when(data.saved_at)} on <span className="break-all">{data.saved_url}</span>. Now explore again on the Overview tab.</Notice></div>}
        {data.problem && <div className="mt-5"><Notice color="pink">{data.problem}</Notice></div>}
        {problem && <div className="mt-5" role="alert"><Notice color="pink">{problem}</Notice></div>}
        {!data.open && (
          <form className="mt-6 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); void call("/browser", "POST", { url: startUrl.trim() || null }); }}>
            <label className="w-full max-w-sm text-[13px]">
              Sign-in page (optional)
              <input className={`${inputCls} mt-1.5`} type="url" placeholder="https://your-site.com/login" value={startUrl} onChange={(e) => setStartUrl(e.target.value)} />
            </label>
            <Button type="submit" disabled={busy}><LogIn className="size-4" strokeWidth={1.8} aria-hidden />{busy ? "Opening the browser…" : data.saved ? "Log in again" : "Open login browser"}</Button>
            {data.saved && <Button type="button" variant="danger" disabled={busy} onClick={() => void call("", "DELETE")}><Trash2 className="size-4" strokeWidth={1.8} aria-hidden />Forget saved login</Button>}
          </form>
        )}
      </section>

      {data.open && (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <p className="mr-auto text-[14px] font-[500]">Sign in below. When you can see a page that needs the login, save it.</p>
            <Button disabled={busy} onClick={() => void call("/save", "POST")}><Save className="size-4" strokeWidth={1.8} aria-hidden />{busy ? "Working…" : "I'm logged in, save it"}</Button>
            <Button variant="secondary" disabled={busy} onClick={() => void call("/browser", "DELETE")}><X className="size-4" strokeWidth={1.8} aria-hidden />Cancel</Button>
          </div>
          <RemoteBrowser base={`${key}/browser`} onGone={reload} />
        </section>
      )}
    </div>
  );
}

/** The login browser, as pictures: clicks and typing are sent to it, and the picture is refreshed. */
function RemoteBrowser({ base, onGone }: { base: string; onGone: () => void }) {
  const [shot, setShot] = useState<{ src: string; url: string } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [hide, setHide] = useState(false);
  const [address, setAddress] = useState("");
  const [sending, setSending] = useState(false);
  const fetching = useRef(false);
  const src = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    if (fetching.current) return;
    fetching.current = true;
    try {
      const res = await fetch(`${API_URL}${base}/screen`, { cache: "no-store" });
      if (res.status === 409) return onGone(); // closed after idling
      if (!res.ok) return;
      const next = URL.createObjectURL(await res.blob());
      if (src.current) URL.revokeObjectURL(src.current);
      src.current = next;
      setShot({ src: next, url: res.headers.get("x-page-url") ?? "" });
    } catch {
      /* the next tick tries again */
    } finally {
      fetching.current = false;
    }
  }, [base, onGone]);

  useEffect(() => {
    const first = setTimeout(refresh, 0);
    const timer = setInterval(refresh, 1500);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      if (src.current) URL.revokeObjectURL(src.current);
    };
  }, [refresh]);

  async function send(action: Action) {
    setSending(true);
    setProblem(null);
    try {
      await api(`${base}/input`, { method: "POST", json: action });
      await refresh();
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setSending(false);
    }
  }

  const click = (e: MouseEvent<HTMLImageElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    void send({ type: "click", x: Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)), y: Math.min(1, Math.max(0, (e.clientY - box.top) / box.height)) });
  };
  const type = (e: FormEvent) => {
    e.preventDefault();
    if (!text) return;
    void send({ type: "type", text });
    setText("");
  };

  return (
    <div className="space-y-4">
      <form className="flex flex-wrap items-center gap-3" onSubmit={type}>
        <label className="w-full max-w-sm">
          <span className="sr-only">Text to type into the page</span>
          <input className={inputCls} type={hide ? "password" : "text"} autoComplete="off" placeholder="1. Click a field below. 2. Type here and press Enter" value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        <Button type="submit" disabled={sending || !text}>Type into page</Button>
        <label className="flex cursor-pointer items-center gap-2 text-[13px]"><input type="checkbox" className="size-5 accent-signal" checked={hide} onChange={(e) => setHide(e.target.checked)} />Hide (passwords)</label>
      </form>
      <div className="flex flex-wrap gap-2">
        {["Enter", "Tab", "Backspace", "Escape"].map((k) => <Button key={k} variant="secondary" disabled={sending} onClick={() => void send({ type: "press", key: k })}>{k}</Button>)}
        <Button variant="secondary" disabled={sending} onClick={() => void send({ type: "scroll", dy: -500 })}>Scroll up</Button>
        <Button variant="secondary" disabled={sending} onClick={() => void send({ type: "scroll", dy: 500 })}>Scroll down</Button>
      </div>
      <form className="flex flex-wrap items-center gap-3" onSubmit={(e) => { e.preventDefault(); if (address) void send({ type: "goto", text: address }); }}>
        <label className="w-full max-w-sm">
          <span className="sr-only">Go to address</span>
          <input className={inputCls} type="url" placeholder="Go to an address" value={address} onChange={(e) => setAddress(e.target.value)} />
        </label>
        <Button type="submit" variant="secondary" disabled={sending || !address}>Go</Button>
      </form>
      {problem && <div role="alert"><Notice color="pink">{problem}</Notice></div>}
      <Window title={shot?.url || "starting…"} className="max-w-[1100px]">
        {shot ? (
          // eslint-disable-next-line @next/next/no-img-element -- a live blob from the login browser
          <img src={shot.src} alt="The login browser. Click to click on the page." onClick={click} className={`aspect-[8/5] w-full bg-white ${sending ? "cursor-wait" : "cursor-pointer"}`} />
        ) : (
          <p className="px-4 py-16 text-[12px] text-[#8c8c89]">Waiting for the first picture…</p>
        )}
      </Window>
    </div>
  );
}
