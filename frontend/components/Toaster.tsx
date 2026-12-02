"use client";

import { useUI } from "@/lib/store";

export function Toaster() {
  const toasts = useUI((s) => s.toasts);
  const dismiss = useUI((s) => s.dismiss);
  return (
    <div aria-live="assertive" className="pointer-events-none fixed inset-x-4 bottom-4 z-50 flex flex-col items-end gap-2 sm:inset-x-auto sm:right-6 sm:bottom-6">
      {toasts.map((t) => (
        <div
          key={t.id}
          role="status"
          className="pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-md bg-ink px-4 py-3 text-[14px] text-canvas shadow-[0_4px_16px_rgba(0,0,0,0.12)]"
        >
          <span className="min-w-0 flex-1 wrap-break-word">{t.message}</span>
          <button onClick={() => dismiss(t.id)} className="-my-1 -mr-1 shrink-0 rounded-full px-2 py-1 text-[13px] font-[480] hover:bg-canvas/15">
            Dismiss
          </button>
        </div>
      ))}
    </div>
  );
}
