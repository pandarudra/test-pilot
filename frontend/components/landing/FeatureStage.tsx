"use client";

import { useId, useRef, useState } from "react";
import { Arcs } from "@/components/landing/Visuals";

export interface Feature {
  title: string;
  body: string;
  shot: string;
  alt: string;
  chrome: string;
}

/** Left: a list of steps. Right: the real product screenshot for the selected step. */
export function FeatureStage({ features }: { features: Feature[] }) {
  const [active, setActive] = useState(0);
  const uid = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKey(e: React.KeyboardEvent, i: number) {
    const next = e.key === "ArrowDown" || e.key === "ArrowRight" ? i + 1 : e.key === "ArrowUp" || e.key === "ArrowLeft" ? i - 1 : null;
    if (next === null) return;
    e.preventDefault();
    const n = (next + features.length) % features.length;
    setActive(n);
    refs.current[n]?.focus();
  }

  return (
    <div className="grid items-center gap-10 lg:grid-cols-[minmax(0,380px)_minmax(0,1fr)] lg:gap-16">
      <div role="tablist" aria-orientation="vertical" aria-label="How TestPilot works" className="order-2 lg:order-1">
        {features.map((f, i) => (
          <div key={f.title} className="border-t border-hairline first:border-t-0">
            <button
              ref={(el) => {
                refs.current[i] = el;
              }}
              role="tab"
              id={`${uid}-tab-${i}`}
              aria-selected={active === i}
              aria-controls={`${uid}-panel`}
              tabIndex={active === i ? 0 : -1}
              onClick={() => setActive(i)}
              onKeyDown={(e) => onKey(e, i)}
              className="group block w-full py-5 text-left"
            >
              <span className={`mb-4 block h-px transition-[width,background-color] duration-500 ease-out ${active === i ? "w-full bg-ink" : "w-10 bg-hairline group-hover:w-16 group-hover:bg-ink-soft"}`} />
              <span className={`block text-[20px] tracking-[-0.3px] transition-colors duration-200 ${active === i ? "font-[500]" : "font-[300] text-ink-soft group-hover:text-ink"}`}>{f.title}</span>
              <span className={`grid transition-[grid-template-rows,opacity] duration-300 ease-out ${active === i ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"}`}>
                <span className="overflow-hidden">
                  <span className="quiet mt-2.5 block max-w-sm text-[15px]">{f.body}</span>
                </span>
              </span>
            </button>
          </div>
        ))}
      </div>

      <div
        role="tabpanel"
        id={`${uid}-panel`}
        aria-labelledby={`${uid}-tab-${active}`}
        className="relative order-1 aspect-[4/3.1] overflow-hidden rounded-[var(--radius-xl)] bg-terminal lg:order-2"
      >
        <Arcs className="absolute inset-0 size-full" />
        <div className="absolute inset-x-[5%] top-[9%] bottom-[-3%] overflow-hidden rounded-t-[14px] border border-white/12 bg-[#101010] shadow-[0_30px_80px_rgba(0,0,0,0.5)]">
          <div className="flex h-8 items-center gap-1.5 border-b border-white/10 px-3.5">
            <span className="size-2 rounded-full bg-[#ff6159]" />
            <span className="size-2 rounded-full bg-[#ffbd2e]" />
            <span className="size-2 rounded-full bg-[#28c940]" />
            <span className="caption ml-auto text-[10px] text-[#8c8c89]">{features[active].chrome}</span>
          </div>
          <div className="relative size-full">
            {features.map((f, i) => (
              // eslint-disable-next-line @next/next/no-img-element -- static screenshots, sized by the frame
              <img
                key={f.shot}
                src={f.shot}
                alt={f.alt}
                width={1120}
                height={760}
                loading={i === 0 ? "eager" : "lazy"}
                className={`absolute top-0 left-0 h-auto w-full transition-opacity duration-500 ${active === i ? "opacity-100" : "opacity-0"}`}
                aria-hidden={active !== i}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
