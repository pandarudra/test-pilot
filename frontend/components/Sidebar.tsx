"use client";

import {
  Activity,
  Bug,
  FileText,
  Globe,
  ChevronsUpDown,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  SlidersHorizontal,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { Dashboard, Settings } from "@/lib/api";
import { authClient } from "@/lib/auth-client";
import { useQueries, useQuery, useUI } from "@/lib/store";
import { LogoMark } from "@/components/Logo";
import { ThemePicker } from "@/components/Theme";
import { cx } from "@/components/ui";

const NAV: { href: string; label: string; icon: LucideIcon; count?: "bugs" }[] =
  [
    { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
    { href: "/projects", label: "Projects", icon: Globe },
    { href: "/runs", label: "Test runs", icon: Activity },
    { href: "/bugs", label: "Bugs", icon: Bug, count: "bugs" },
    { href: "/reports", label: "Reports", icon: FileText },
  ];

// `in-data-[nav=collapsed]` matches <html data-nav="collapsed">, set before paint, so there is no layout jump.
// Every class is spelled out in full: Tailwind only generates classes it can read in the source.
const R = {
  hidden: "in-data-[nav=collapsed]:lg:hidden",
  block: "in-data-[nav=collapsed]:lg:block",
  grid: "in-data-[nav=collapsed]:lg:grid",
  center: "in-data-[nav=collapsed]:lg:justify-center",
  px0: "in-data-[nav=collapsed]:lg:px-0",
  gap2: "in-data-[nav=collapsed]:lg:gap-2",
  mb6: "in-data-[nav=collapsed]:lg:mb-6",
  mxAuto: "in-data-[nav=collapsed]:lg:mx-auto",
  size10: "in-data-[nav=collapsed]:lg:size-10",
  w76: "in-data-[nav=collapsed]:lg:w-[76px]",
} as const;
const labelCls = "in-data-[nav=collapsed]:lg:sr-only";

function isCurrent(path: string, href: string) {
  return path === href || path.startsWith(href + "/");
}

function NavItem({
  href,
  label,
  icon: Icon,
  current,
  count,
}: {
  href: string;
  label: string;
  icon: LucideIcon;
  current: boolean;
  count?: number;
}) {
  const collapsed = useUI((s) => s.navCollapsed);
  return (
    <Link
      href={href}
      aria-current={current ? "page" : undefined}
      title={collapsed ? label : undefined}
      className={cx(
        "relative flex min-h-11 items-center gap-3 rounded-full px-4 text-[13px] transition-colors duration-150 lg:min-h-10",
        R.center,
        R.px0,
        current
          ? "bg-ink font-[500] text-canvas"
          : "text-ink-soft hover:bg-surface-soft hover:text-ink",
      )}
    >
      <Icon className="size-[18px] shrink-0" strokeWidth={1.6} aria-hidden />
      <span className={labelCls}>{label}</span>
      {count ? (
        <>
          <span
            className={cx(
              "ml-auto min-w-6 rounded-chip px-1.5 text-center text-[11px] leading-6 font-[500] tabular-nums",
              R.hidden,
              current ? "bg-canvas text-ink" : "bg-block-pink text-ink",
            )}
          >
            {count}
            <span className="sr-only"> open</span>
          </span>
          <span
            aria-hidden
            className={cx(
              "absolute top-2 right-3 hidden size-2 rounded-full bg-[#e5735a]",
              R.block,
            )}
          />
        </>
      ) : null}
    </Link>
  );
}

function NavList({ path }: { path: string | null }) {
  const { data } = useQuery<Dashboard>("/api/dashboard");
  return (
    <>
      <ul className="space-y-1">
        {NAV.map((n) => (
          <li key={n.href}>
            <NavItem
              {...n}
              current={path !== null && isCurrent(path, n.href)}
              count={n.count === "bugs" ? data?.open_bugs : undefined}
            />
          </li>
        ))}
      </ul>
      <ul className="mt-auto space-y-1 pt-6">
        <li>
          <NavItem
            href="/settings"
            label="Settings"
            icon={SlidersHorizontal}
            current={path !== null && isCurrent(path, "/settings")}
          />
        </li>
      </ul>
    </>
  );
}

function AccountMenu() {
  const { data: session } = authClient.useSession();
  const { data: settings } = useQuery<Settings>("/api/settings");
  const collapsed = useUI((s) => s.navCollapsed);
  const email = session?.user.email ?? "";
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; bottom: number; width: number }>({ left: 0, bottom: 0, width: 260 });
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  // Fixed positioning, because the sidebar clips its own overflow while it animates.
  function toggle() {
    if (!open && button.current) {
      const r = button.current.getBoundingClientRect();
      setPos(
        collapsed && window.innerWidth >= 1024
          ? { left: r.right + 12, bottom: window.innerHeight - r.bottom, width: 264 }
          : { left: r.left, bottom: window.innerHeight - r.top + 8, width: Math.max(r.width, 224) },
      );
    }
    setOpen(!open);
  }

  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      close();
      button.current?.focus();
    };
    const onPointer = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!panel.current?.contains(t) && !button.current?.contains(t)) close();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    window.addEventListener("resize", close);
    panel.current?.querySelector<HTMLElement>("[role=radio][aria-checked=true]")?.focus();
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  async function signOut() {
    await authClient.signOut();
    useQueries.getState().clear(); // the next person must never see this account's cached data
    window.location.replace("/login"); // a full load: no leftover client state, no ?next= from a refresh
  }

  return (
    <div className="mt-4 border-t border-hairline pt-3">
      <button
        ref={button}
        onClick={toggle}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Account: ${email || "signed in"}`}
        title={collapsed ? email : undefined}
        className={cx(
          "flex min-h-12 w-full items-center gap-3 rounded-[14px] px-2 text-left transition-colors duration-150 hover:bg-surface-soft aria-expanded:bg-surface-soft",
          R.center,
          R.px0,
        )}
      >
        <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-full bg-ink text-[12px] font-[600] text-canvas uppercase">
          {email.charAt(0) || "·"}
        </span>
        <span className={cx("min-w-0 flex-1 truncate text-[13px] font-[500]", labelCls)}>{email || "Signed in"}</span>
        <ChevronsUpDown className={cx("size-4 shrink-0 text-ink-soft", R.hidden)} strokeWidth={1.6} aria-hidden />
      </button>

      {open && (
        <div
          ref={panel}
          role="dialog"
          aria-label="Account"
          style={{ left: pos.left, bottom: pos.bottom, width: pos.width }}
          className="fixed z-50 rounded-[16px] border border-hairline bg-panel p-2 shadow-[0_8px_30px_rgba(0,0,0,0.18)]"
        >
          <div className="px-3 pt-2 pb-3">
            <p className="caption text-ink-soft">Signed in as</p>
            <p className="mt-2 text-[13px] font-[500] break-all">{email}</p>
          </div>
          <div className="space-y-2 border-t border-hairline px-1 py-3">
            <p className="caption px-2 text-ink-soft">Theme</p>
            <ThemePicker />
          </div>
          <div className="border-t border-hairline pt-2">
            <button
              onClick={signOut}
              className="flex min-h-10 w-full items-center gap-3 rounded-[10px] px-3 text-[13px] font-[500] transition-colors duration-150 hover:bg-surface-soft"
            >
              <LogOut className="size-4 text-ink-soft" strokeWidth={1.7} aria-hidden />
              Sign out
            </button>
            {settings && (
              <p className="px-3 pt-2 pb-1 text-[11px] text-ink-soft">
                {settings.llm_enabled ? `AI: ${settings.llm_model}` : "AI off"} · {settings.database}
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function Wordmark({ compact = false }: { compact?: boolean }) {
  return (
    <Link
      href="/"
      aria-label="TestPilot home"
      className="flex items-center gap-2.5 text-[15px] font-[600] tracking-[-0.3px]"
    >
      <LogoMark />
      <span className={compact ? "" : labelCls}>TestPilot</span>
    </Link>
  );
}

/** Desktop: a floating rounded panel that collapses to an icon rail. Below 1024px: a bar with a full-screen menu. */
export function Sidebar({ path }: { path: string | null }) {
  const open = useUI((s) => s.navOpen);
  const setOpen = useUI((s) => s.setNavOpen);
  const collapsed = useUI((s) => s.navCollapsed);
  const setCollapsed = useUI((s) => s.setNavCollapsed);

  useEffect(() => setOpen(false), [path, setOpen]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [open, setOpen]);

  return (
    <>
      {/* phone / tablet bar */}
      <div className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-hairline bg-canvas px-4 lg:hidden">
        <Wordmark compact />
        <button
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          aria-controls="site-nav"
          aria-label={open ? "Close menu" : "Open menu"}
          className="grid size-11 place-items-center rounded-full bg-surface-soft transition-colors hover:bg-hairline"
        >
          {open ? (
            <X className="size-5" strokeWidth={1.6} aria-hidden />
          ) : (
            <Menu className="size-5" strokeWidth={1.6} aria-hidden />
          )}
        </button>
      </div>

      <nav
        id="site-nav"
        aria-label="Main"
        className={cx(
          "flex flex-col bg-canvas p-4 transition-[width] duration-200 ease-out",
          // overlay below lg; from lg an inset rounded panel (like the landing page's cards) that can collapse
          "fixed inset-x-0 top-14 bottom-0 z-20 overflow-y-auto lg:sticky lg:top-3 lg:z-auto lg:m-3 lg:h-[calc(100svh-1.5rem)] lg:w-64 lg:shrink-0 lg:overflow-x-hidden lg:rounded-xl lg:border lg:border-hairline lg:bg-panel lg:p-4",
          R.w76,
          open ? "flex" : "hidden lg:flex",
        )}
      >
        <div
          className={cx(
            "mb-8 hidden items-center justify-between gap-2 px-2 lg:flex",
            R.mb6,
            R.center,
            R.px0,
          )}
        >
          <span className={R.hidden}>
            <Wordmark />
          </span>
          {/* Collapsed, this one button is the logo and turns into the expand icon on hover or keyboard focus. */}
          <button
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-pressed={collapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            className={cx(
              "group grid size-9 shrink-0 place-items-center rounded-full text-ink-soft transition-colors hover:bg-surface-soft hover:text-ink",
              R.size10,
            )}
          >
            <PanelLeftClose
              className={cx("size-[18px]", R.hidden)}
              strokeWidth={1.6}
              aria-hidden
            />
            <span className={cx("hidden place-items-center", R.grid)}>
              <span className="grid transition-opacity duration-150 [grid-area:1/1] group-hover:opacity-0 group-focus-visible:opacity-0">
                <LogoMark />
              </span>
              <PanelLeftOpen
                className="size-[18px] place-self-center opacity-0 transition-opacity duration-150 [grid-area:1/1] group-hover:opacity-100 group-focus-visible:opacity-100"
                strokeWidth={1.6}
                aria-hidden
              />
            </span>
          </button>
        </div>

        <Link
          href="/projects/new"
          title={collapsed ? "New project" : undefined}
          className={cx(
            "mb-8 flex min-h-11 items-center justify-center gap-2 rounded-full text-[13px] font-[500] ring-1 ring-inset ring-hairline transition-[background-color,box-shadow,transform] duration-150 hover:bg-surface-soft hover:ring-ink-soft active:scale-[0.97] lg:min-h-10",
            R.size10,
            R.mxAuto,
            R.mb6,
          )}
        >
          <Plus
            className="size-[18px] shrink-0"
            strokeWidth={1.8}
            aria-hidden
          />
          <span className={labelCls}>New project</span>
        </Link>
        <p className={cx("caption mb-3 px-4 text-ink-soft", R.hidden)}>
          Workspace
        </p>
        <NavList path={path} />
        <AccountMenu />
      </nav>
    </>
  );
}

export function ActiveSidebar() {
  return <Sidebar path={usePathname()} />;
}
