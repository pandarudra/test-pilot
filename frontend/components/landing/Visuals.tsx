import { useId } from "react";

/** Small seeded PRNG so every render produces the same terrain. */
function rng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const W = 1600;
const H = 900;

function ridge(seed: number, base: number, amp: number, rough: number) {
  const r = rng(seed);
  const phases = [r() * 6.28, r() * 6.28, r() * 6.28];
  const pts: string[] = [];
  for (let x = 0; x <= W; x += 8) {
    const t = x / W;
    const y =
      base +
      Math.sin(t * 5.2 + phases[0]) * amp +
      Math.sin(t * 11.7 + phases[1]) * amp * 0.45 +
      Math.sin(t * 27 + phases[2]) * amp * 0.16 * rough +
      (r() - 0.5) * amp * 0.12 * rough;
    pts.push(`${x},${y.toFixed(1)}`);
  }
  return `M0,${H} L${pts.join(" L")} L${W},${H} Z`;
}

/**
 * Layered ridgelines under a dusk sky: the "horizon" panel from the design reference,
 * drawn as SVG so it is crisp at any size and weighs a few KB.
 */
export function Horizon({ seed = 7, glow = 0.55, className = "" }: { seed?: number; glow?: number; className?: string }) {
  const id = useId().replace(/:/g, "");
  const layers = [
    { base: 520, amp: 46, color: "#6c7c9c", fog: 0.5 },
    { base: 585, amp: 52, color: "#52627f", fog: 0.42 },
    { base: 650, amp: 58, color: "#3a4863", fog: 0.34 },
    { base: 725, amp: 54, color: "#252f44", fog: 0.25 },
    { base: 800, amp: 40, color: "#141a28", fog: 0 },
  ];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true" className={`horizon-art ${className}`}>
      <defs>
        <linearGradient id={`${id}-sky`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1d2640" />
          <stop offset="0.38" stopColor="#4b4e72" />
          <stop offset="0.6" stopColor="#b3777f" />
          <stop offset="0.74" stopColor="#e8a574" />
          <stop offset="1" stopColor="#f3cf9a" />
        </linearGradient>
        <radialGradient id={`${id}-sun`} cx="0.56" cy="0.66" r="0.42">
          <stop offset="0" stopColor="#ffe3b0" stopOpacity={glow} />
          <stop offset="1" stopColor="#ffe3b0" stopOpacity="0" />
        </radialGradient>
        {layers.map((l, i) => (
          <linearGradient key={i} id={`${id}-fog${i}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#f0c9a0" stopOpacity={l.fog} />
            <stop offset="0.5" stopColor="#f0c9a0" stopOpacity="0" />
          </linearGradient>
        ))}
        <filter id={`${id}-grain`} x="0" y="0" width="100%" height="100%">
          <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed={seed} />
          <feColorMatrix values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 0.55 0" />
        </filter>
      </defs>
      <rect width={W} height={H} fill={`url(#${id}-sky)`} />
      <rect width={W} height={H} fill={`url(#${id}-sun)`} />
      {layers.map((l, i) => (
        <g key={i}>
          <path d={ridge(seed * 31 + i * 17, l.base, l.amp, 1 + i * 0.25)} fill={l.color} />
          {l.fog > 0 && <path d={ridge(seed * 31 + i * 17, l.base, l.amp, 1 + i * 0.25)} fill={`url(#${id}-fog${i})`} />}
        </g>
      ))}
      <rect width={W} height={H} filter={`url(#${id}-grain)`} opacity="0.1" style={{ mixBlendMode: "overlay" }} />
    </svg>
  );
}

/** Concentric glowing arcs: the backdrop behind product windows. */
export function Arcs({ className = "" }: { className?: string }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg viewBox="0 0 800 560" preserveAspectRatio="xMidYMax slice" aria-hidden="true" className={className}>
      <defs>
        <radialGradient id={`${id}-g`} cx="0.5" cy="1" r="0.75">
          <stop offset="0" stopColor="#3fd9b8" stopOpacity="0.55" />
          <stop offset="0.5" stopColor="#1e8f7e" stopOpacity="0.18" />
          <stop offset="1" stopColor="#0b0b0b" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="800" height="560" fill={`url(#${id}-g)`} />
      {Array.from({ length: 9 }, (_, i) => {
        const r = 150 + i * 46;
        return <ellipse key={i} cx="400" cy="640" rx={r * 1.5} ry={r * 0.9} fill="none" stroke="#3fd9b8" strokeOpacity={0.5 - i * 0.045} strokeWidth="1.2" />;
      })}
    </svg>
  );
}

export function Glyph({ name }: { name: "browser" | "model" | "shield" | "report" }) {
  const common = { fill: "none", stroke: "currentColor", strokeWidth: 1.4, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  return (
    <svg viewBox="0 0 24 24" className="size-6" aria-hidden="true">
      {name === "browser" && (
        <>
          <rect x="3" y="4.5" width="18" height="15" rx="2.5" {...common} />
          <path d="M3 9h18" {...common} />
          <circle cx="6.2" cy="6.8" r=".5" fill="currentColor" />
        </>
      )}
      {name === "model" && (
        <>
          <circle cx="12" cy="12" r="2.2" {...common} />
          <path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8" {...common} />
        </>
      )}
      {name === "shield" && <path d="M12 3l7 3v5.2c0 4.3-2.9 7.6-7 9.3-4.1-1.7-7-5-7-9.3V6l7-3z" {...common} />}
      {name === "report" && (
        <>
          <path d="M6 3.5h8.5L19 8v12.5H6z" {...common} />
          <path d="M14.5 3.5V8H19M9 13h7M9 16.5h5" {...common} />
        </>
      )}
    </svg>
  );
}
