"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useEffect } from "react";
import { create } from "zustand";
import { useUI } from "@/lib/store";

export type ThemeChoice = "system" | "light" | "dark";
const KEY = "tp-theme";

/** Runs before first paint so there is no flash of the wrong theme. Mirrors apply() below. */
export const THEME_SCRIPT = `try{var d=document.documentElement,t=localStorage.getItem("${KEY}");if(t==="light"||t==="dark")d.dataset.theme=t;if(localStorage.getItem("tp-nav")==="collapsed")d.dataset.nav="collapsed"}catch(e){}`;

function apply(choice: ThemeChoice) {
  if (choice === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = choice;
}

interface ThemeState {
  choice: ThemeChoice;
  setChoice: (c: ThemeChoice) => void;
}

export const useTheme = create<ThemeState>()((set) => ({
  choice: "system",
  setChoice(choice) {
    try {
      if (choice === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, choice);
    } catch {
      /* private mode: the choice still applies for this session */
    }
    apply(choice);
    set({ choice });
  },
}));

/** Reads the stored choice once after hydration (the server cannot know it). */
export function ThemeSync() {
  useEffect(() => {
    try {
      const stored = localStorage.getItem(KEY);
      if (stored === "light" || stored === "dark") useTheme.setState({ choice: stored });
      useUI.setState({ navCollapsed: localStorage.getItem("tp-nav") === "collapsed" });
    } catch {
      /* ignore */
    }
  }, []);
  return null;
}

const CHOICES: { value: ThemeChoice; label: string; Icon: typeof Sun }[] = [
  { value: "system", label: "System", Icon: Monitor },
  { value: "light", label: "Light", Icon: Sun },
  { value: "dark", label: "Dark", Icon: Moon },
];

/** Compact icon-only theme switch. Styled for dark surfaces (the landing footer is dark in both themes). */
export function ThemeToggle({ className = "" }: { className?: string }) {
  const choice = useTheme((s) => s.choice);
  const setChoice = useTheme((s) => s.setChoice);
  return (
    <div role="group" aria-label="Color theme" className={`inline-flex gap-0.5 rounded-full border border-white/15 p-0.5 ${className}`}>
      {CHOICES.map(({ value, label, Icon }) => (
        <button
          key={value}
          aria-pressed={choice === value}
          aria-label={`${label} theme`}
          title={`${label} theme`}
          onClick={() => setChoice(value)}
          className="grid size-11 place-items-center rounded-full text-white/65 transition-colors duration-150 hover:bg-white/10 hover:text-white aria-pressed:bg-white aria-pressed:text-[#0d0d0d] sm:size-10"
        >
          <Icon className="size-4" strokeWidth={1.7} aria-hidden />
        </button>
      ))}
    </div>
  );
}

/** Three-way theme picker with icons, for menus. */
export function ThemePicker() {
  const choice = useTheme((s) => s.choice);
  const setChoice = useTheme((s) => s.setChoice);
  return (
    <div role="radiogroup" aria-label="Color theme" className="grid grid-cols-3 gap-1 rounded-[10px] bg-surface-soft p-1">
      {CHOICES.map(({ value, label, Icon }) => (
        <button
          key={value}
          role="radio"
          aria-checked={choice === value}
          onClick={() => setChoice(value)}
          className="flex min-h-14 flex-col items-center justify-center gap-1.5 rounded-[8px] text-[11px] font-[500] text-ink-soft transition-colors duration-150 hover:text-ink aria-checked:bg-panel aria-checked:text-ink aria-checked:shadow-[0_1px_2px_rgba(0,0,0,0.12)]"
        >
          <Icon className="size-4" strokeWidth={1.7} aria-hidden />
          {label}
        </button>
      ))}
    </div>
  );
}
