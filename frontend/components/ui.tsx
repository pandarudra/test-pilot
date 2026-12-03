import { Search } from "lucide-react";
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { Arcs, Horizon } from "@/components/landing/Visuals";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

// ---------- type ----------

/** Mono micro-label (section names, ids, column heads). Taxonomy only, never body copy. */
export function Caption({ children, className, as: Tag = "div" }: { children: ReactNode; className?: string; as?: "div" | "span" | "h2" | "h3" }) {
  return <Tag className={cx("caption", className)}>{children}</Tag>;
}

/** Page opener, as on the landing page: mono label, light display title, quiet lead. */
export function PageHeader({
  title,
  lead,
  label,
  kicker,
  children,
  compact = false,
}: {
  title: ReactNode;
  lead?: ReactNode;
  label?: string;
  /** A breadcrumb link; replaces the label. */
  kicker?: ReactNode;
  children?: ReactNode;
  compact?: boolean;
}) {
  return (
    <header className="rise mb-12 flex flex-wrap items-end justify-between gap-x-8 gap-y-6">
      <div className="min-w-0 max-w-3xl">
        {kicker ? <div className="mb-4 text-[13px] font-[500]">{kicker}</div> : label && <p className="caption mb-4 text-ink-soft">{label}</p>}
        <h1
          className={cx(
            "leading-[1.05] font-[300] wrap-break-word",
            compact ? "text-[clamp(20px,2.2vw,26px)] tracking-[-0.03em]" : "text-[clamp(26px,3vw,36px)] tracking-[-0.04em]",
          )}
        >
          {title}
        </h1>
        {lead && <p className="quiet mt-3 max-w-[56ch] text-[14px] leading-[1.55]">{lead}</p>}
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </header>
  );
}

export function SectionTitle({ children, label, aside }: { children: ReactNode; label?: string; aside?: ReactNode }) {
  return (
    <div className="mb-6">
      {label && <p className="caption mb-3 text-ink-soft">{label}</p>}
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="text-[clamp(17px,1.6vw,20px)] leading-[1.15] font-[300] tracking-[-0.03em]">{children}</h2>
        {aside}
      </div>
    </div>
  );
}

// ---------- buttons (pills) ----------

type Variant = "primary" | "secondary" | "ghost" | "danger" | "onDark" | "onDarkQuiet";
const variants: Record<Variant, string> = {
  primary: "bg-ink text-canvas hover:opacity-85",
  secondary: "bg-transparent text-ink ring-1 ring-inset ring-hairline hover:bg-surface-soft hover:ring-ink-soft",
  ghost: "text-ink hover:bg-surface-soft",
  danger: "bg-transparent text-ink ring-1 ring-inset ring-hairline hover:bg-block-pink hover:ring-transparent",
  // for use on the horizon panels, whose text is white in both themes
  onDark: "bg-white text-[#0d0d0d] hover:opacity-90",
  onDarkQuiet: "bg-black/35 text-white ring-1 ring-inset ring-white/30 hover:bg-black/55",
};
const btnBase =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-5 sm:min-h-10 text-[13px] leading-none font-[500] tracking-[-0.1px] whitespace-nowrap transition-[background-color,box-shadow,opacity,transform] duration-150 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-45";

export function Button({ variant = "primary", className, ...props }: ComponentProps<"button"> & { variant?: Variant }) {
  return <button className={cx(btnBase, variants[variant], className)} {...props} />;
}

export function ButtonLink({ variant = "primary", className, ...props }: ComponentProps<typeof Link> & { variant?: Variant }) {
  return <Link className={cx(btnBase, variants[variant], className)} {...props} />;
}

export function A({ variant = "secondary", className, ...props }: ComponentProps<"a"> & { variant?: Variant }) {
  return <a className={cx(btnBase, variants[variant], className)} {...props} />;
}

/** Inline text link: hairline underline that darkens on hover. */
export function TextLink({ className, ...props }: ComponentProps<typeof Link>) {
  return <Link className={cx("font-[500] underline decoration-hairline decoration-1 underline-offset-4 transition-colors hover:decoration-ink", className)} {...props} />;
}

// ---------- surfaces ----------

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("rounded-lg border border-hairline bg-panel p-6", className)}>{children}</div>;
}

export type BlockColor = "lime" | "lilac" | "cream" | "mint" | "pink" | "coral" | "navy";
export const blockBg: Record<BlockColor, string> = {
  lime: "bg-block-lime",
  lilac: "bg-block-lilac",
  cream: "bg-block-cream",
  mint: "bg-block-mint",
  pink: "bg-block-pink",
  coral: "bg-block-coral",
  navy: "bg-terminal text-terminal-ink",
};

/** A state-tinted panel (running, failed, healthy). Edge to edge on phones. */
export function Block({ color, children, className }: { color: BlockColor; children: ReactNode; className?: string }) {
  return (
    <section className={cx("-mx-4 border-y border-hairline px-6 py-8 sm:mx-0 sm:rounded-xl sm:border sm:p-10", blockBg[color], className)}>
      {children}
    </section>
  );
}

/** The landing page's hero panel at app scale: dusk landscape under white text. */
export function HorizonPanel({ children, seed = 7, glow = 0.55, className }: { children: ReactNode; seed?: number; glow?: number; className?: string }) {
  return (
    <section className={cx("relative -mx-4 overflow-hidden bg-terminal text-white sm:mx-0 sm:rounded-xl", className)}>
      <Horizon seed={seed} glow={glow} className="absolute inset-0" />
      <div className="absolute inset-0 bg-gradient-to-b from-[#080c1a]/70 via-[#080c1a]/35 to-[#080c1a]/10" aria-hidden />
      <div className="relative px-6 py-8 sm:p-10 lg:p-12 [text-shadow:0_1px_24px_rgba(8,12,26,0.55)]">{children}</div>
    </section>
  );
}

/** Dark panel on teal arcs: the stage that product windows and callouts sit on. */
export function Stage({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("relative overflow-hidden rounded-xl bg-terminal text-terminal-ink", className)}>
      <Arcs className="absolute inset-0 size-full opacity-50" />
      <div className="relative">{children}</div>
    </div>
  );
}

/** Product window frame (traffic lights + mono title), used for evidence and logs. */
export function Window({ title, children, className, bodyClassName }: { title: string; children: ReactNode; className?: string; bodyClassName?: string }) {
  return (
    <figure className={cx("overflow-hidden rounded-[14px] border border-hairline bg-terminal text-terminal-ink", className)}>
      <figcaption className="flex h-9 items-center gap-1.5 border-b border-white/10 px-3.5">
        <span className="size-2 rounded-full bg-[#ff6159]" />
        <span className="size-2 rounded-full bg-[#ffbd2e]" />
        <span className="size-2 rounded-full bg-[#28c940]" />
        <span className="caption ml-auto truncate pl-3 text-[10px] text-[#8c8c89]">{title}</span>
      </figcaption>
      <div className={bodyClassName}>{children}</div>
    </figure>
  );
}

export function Stat({ label, value, note, onDark = false }: { label: string; value: ReactNode; note?: string; onDark?: boolean }) {
  return (
    <div>
      <div className="text-[clamp(26px,2.6vw,34px)] leading-none font-[200] tracking-[-0.04em] tabular-nums">{value}</div>
      <div className="mt-3 text-[13px] font-[500]">{label}</div>
      {note && <div className={cx("mt-0.5 text-[12px] leading-snug", onDark ? "text-white/80" : "text-ink-soft")}>{note}</div>}
    </div>
  );
}

// ---------- status chips ----------

const tone: Record<string, string> = {
  passed: "bg-block-mint",
  completed: "bg-block-mint",
  resolved: "bg-block-mint",
  failed: "bg-block-pink",
  open: "bg-block-pink",
  error: "bg-block-cream",
  critical: "bg-ink text-canvas",
  high: "bg-block-coral",
  medium: "bg-block-cream",
  needs_review: "bg-block-lilac",
  needs_clarification: "bg-block-lilac",
  confirmed: "bg-block-pink",
  suspected: "bg-block-cream",
  flaky: "bg-block-cream",
  works_as_intended: "bg-block-mint",
  partially_failed: "bg-block-pink",
  infrastructure_error: "bg-block-cream",
  timed_out: "bg-block-cream",
  running: "bg-block-lilac",
  queued: "bg-block-lilac",
  ai: "bg-block-lilac",
  active: "bg-block-mint",
  expired: "bg-block-cream",
  revoked: "bg-block-pink",
};
export function Badge({ value, className, onDark = false }: { value: string | null | undefined; className?: string; onDark?: boolean }) {
  if (!value) return null;
  return (
    <span
      className={cx(
        "inline-flex h-6 items-center gap-1.5 rounded-chip px-2 text-[11px] leading-none font-[500] whitespace-nowrap",
        onDark ? "bg-black/45 text-white" : (tone[value] ?? "bg-surface-soft"),
        className,
      )}
    >
      {value === "running" && <span className={cx("size-1.5 animate-pulse rounded-full", onDark ? "bg-signal" : "bg-ink")} aria-hidden />}
      {value.replaceAll("_", " ")}
    </span>
  );
}

export function Progress({ value, label, onDark = false }: { value: number; label: string; onDark?: boolean }) {
  return (
    <div className={cx("h-px w-full", onDark ? "bg-white/25" : "bg-hairline")} role="progressbar" aria-label={label} aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
      <div className={cx("h-[3px] -translate-y-px rounded-full transition-[width] duration-500 ease-out", onDark ? "bg-white" : "bg-ink")} style={{ width: `${Math.max(2, value)}%` }} />
    </div>
  );
}

// ---------- states ----------

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="space-y-4" aria-busy="true" aria-label={label}>
      <div className="h-10 w-2/5 animate-pulse rounded-md bg-surface-soft" />
      <div className="h-44 animate-pulse rounded-xl bg-surface-soft" />
      <div className="h-24 animate-pulse rounded-lg bg-surface-soft" />
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-4 rounded-lg bg-block-pink px-6 py-5">
      <div className="min-w-0">
        <div className="font-[500]">That didn&rsquo;t work</div>
        <div className="mt-0.5 text-[13px] wrap-break-word text-ink-soft">{message}</div>
      </div>
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

/** Empty states borrow the landing page's teal arcs so a blank screen still feels designed. */
export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-hairline bg-panel px-6 py-14 sm:px-12 sm:py-16">
      <Arcs className="pointer-events-none absolute inset-0 size-full opacity-45" />
      <div className="relative">
        <h2 className="text-[clamp(17px,1.8vw,21px)] leading-[1.15] font-[300] tracking-[-0.03em]">{title}</h2>
        {children && <p className="quiet mt-3 max-w-[48ch] text-[14px]">{children}</p>}
        {action && <div className="mt-8">{action}</div>}
      </div>
    </div>
  );
}

export function Notice({ children, color = "cream" }: { children: ReactNode; color?: BlockColor }) {
  return <div className={cx("rounded-md px-4 py-3 text-[13px] leading-snug", blockBg[color])}>{children}</div>;
}

// ---------- data ----------

/** Open table: rules, not boxes. */
export function Table({ head, children, minWidth = 640 }: { head: string[]; children: ReactNode; minWidth?: number }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[14px]" style={{ minWidth }}>
        <thead>
          <tr className="border-y border-hairline">
            {head.map((h) => (
              <th key={h} scope="col" className="caption px-3 py-4 font-normal text-ink-soft first:pl-0">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="[&>tr]:border-b [&>tr]:border-hairline-soft [&>tr]:transition-colors [&>tr:hover]:bg-surface-soft/60 [&_td]:px-3 [&_td]:py-4 [&_td]:align-top [&_td:first-child]:pl-0">
          {children}
        </tbody>
      </table>
    </div>
  );
}

export function Pre({ children }: { children: ReactNode }) {
  return <pre className="max-h-80 overflow-auto rounded-[14px] bg-terminal p-4 font-mono text-[11.5px] leading-[1.7] whitespace-pre-wrap text-terminal-ink wrap-break-word">{children}</pre>;
}

export const inputCls =
  "min-h-11 w-full rounded-md border border-hairline bg-panel px-3.5 py-2 text-[16px] outline-none sm:min-h-10 sm:text-[13px] transition-[border-color,box-shadow] duration-150 placeholder:text-ink-soft hover:border-ink-soft focus:border-ink focus:ring-1 focus:ring-ink";

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-full border border-hairline p-1">
      {options.map((o) => (
        <button
          key={o.value}
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className="min-h-9 rounded-full px-4 text-[13px] font-[500] text-ink-soft transition-colors duration-150 hover:text-ink aria-pressed:bg-ink aria-pressed:text-canvas"
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function when(iso: string | null | undefined) {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function pct(n: number | null | undefined) {
  return n === null || n === undefined ? "—" : `${Math.round(n * 100)}%`;
}

/** Text field with a leading search icon. Pass the same props as an input. */
export function SearchInput({ className, ...props }: ComponentProps<"input">) {
  return (
    <span className="relative block">
      <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-ink-soft" strokeWidth={1.8} aria-hidden />
      <input type="search" className={cx(inputCls, "pl-10", className)} {...props} />
    </span>
  );
}
