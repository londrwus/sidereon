import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  animate,
  motion,
  useInView,
  useMotionValue,
  useReducedMotion,
} from "motion/react";
import {
  ArrowRightIcon,
  EyeIcon,
  LockSimpleIcon,
  ProhibitIcon,
} from "@phosphor-icons/react";
import { cn } from "@/lib/utils";
import { usePlaying } from "../components/inview";
import { EASE } from "../components/utils";
import "./connect.css";

const ONCE = { once: true, amount: 0.25 } as const;
const V = "/assets/venues/";
const M = "/assets/marks/";
const C = "/assets/landing/connect/";

type Connector = {
  name: string;
  img?: string;
  mono?: string;
  tint?: string;
  monoCls?: string;
};

const ROWS: { label: string; items: Connector[] }[] = [
  {
    label: "Brokers · 5",
    items: [
      { name: "Trading 212", img: `${V}trading212.webp` },
      { name: "IBKR", img: `${V}interactivebrokers.webp` },
      { name: "Alpaca", img: `${V}alpaca.webp` },
      { name: "Tradier", img: `${V}tradier.webp` },
      { name: "eToro", img: `${V}etoro.webp` },
    ],
  },
  {
    label: "Wallets · 5",
    items: [
      { name: "Phantom", img: `${V}phantom.webp` },
      { name: "Solflare", img: `${V}solflare.webp` },
      { name: "EVM wallet", img: `${C}eth.webp` },
      { name: "Bitcoin", img: `${M}btc.webp` },
      { name: "Polymarket", img: `${V}polymarket.webp` },
    ],
  },
  {
    label: "Exchanges · 5",
    items: [
      { name: "Binance", img: `${V}binance.webp` },
      { name: "Coinbase", img: `${V}coinbase.webp` },
      { name: "Kraken", img: `${V}kraken.webp` },
      { name: "OKX", img: `${V}okx.webp` },
      { name: "Bybit", img: `${V}bybit.webp` },
    ],
  },
];

const HOLDINGS = [
  [
    { sym: "VWRL", val: "$52.6k", img: `${M}vwrl.webp` },
    { sym: "BTC", val: "$20.2k", img: `${M}btc.webp` },
    { sym: "NVDA", val: "$11.7k", img: `${M}nvda.webp` },
  ],
  [
    { sym: "TSLA", val: "$10.3k", img: `${M}tsla.webp` },
    { sym: "SOL", val: "$6.2k", img: `${M}sol.webp` },
    { sym: "USDC", val: "$11.5k", img: `${C}usdc.webp` },
  ],
];

/** `chip` = the connector on the left this account came in through (hovering one lights the other). */
const ACCOUNTS = [
  {
    name: "Interactive Brokers",
    chip: "IBKR",
    sub: "Broker · CSV import",
    val: "$65,416",
    img: `${V}interactivebrokers.webp`,
  },
  {
    name: "Phantom",
    chip: "Phantom",
    sub: "Solana wallet · live",
    val: "$21,730",
    img: `${V}phantom.webp`,
  },
  {
    name: "Trading 212",
    chip: "Trading 212",
    sub: "Broker · API key",
    val: "$20,061",
    img: `${V}trading212.webp`,
  },
  {
    name: "Solflare",
    chip: "Solflare",
    sub: "Solana wallet · live",
    val: "$17,770",
    img: `${V}solflare.webp`,
  },
];

const rowOf = (name: string) =>
  ROWS.findIndex((row) => row.items.some((c) => c.name === name));

/** Ambient pulses: each wire sends one every PULSE.every s, rows offset by PULSE.gap so one lands at the hub every gap. */
const PULSE = { start: 2.2, travel: 2, every: 6, gap: 2 } as const;

const STEPS = ["Pick", "Paste a key or tap Phantom", "See it all, live"];
const TRUST = [
  { Icon: LockSimpleIcon, text: "Keys encrypted" },
  { Icon: EyeIcon, text: "Read-only" },
  { Icon: ProhibitIcon, text: "Never moves money" },
];

/** Curves in stage px: rows' wires sit at y 0 / 110 / 220 (+1.5), all meeting the join at (160, 110). */
/** One wire per row: from the row's last chip to the hub, measured from the real layout so it never drifts. */
function useWires(
  grid: React.RefObject<HTMLDivElement | null>,
  hub: React.RefObject<HTMLSpanElement | null>,
) {
  const [wires, setWires] = useState<string[]>([]);
  useLayoutEffect(() => {
    const g = grid.current;
    if (!g) return;
    const measure = () => {
      const h = hub.current;
      if (!h || h.offsetParent === null) return setWires([]);
      const at = (el: HTMLElement) => {
        let x = 0;
        let y = 0;
        for (
          let n: HTMLElement | null = el;
          n && n !== g;
          n = n.offsetParent as HTMLElement | null
        ) {
          x += n.offsetLeft;
          y += n.offsetTop;
        }
        return { x, y, w: el.offsetWidth, h: el.offsetHeight };
      };
      const hb = at(h);
      const hx = hb.x + hb.w / 2;
      const hy = hb.y + hb.h / 2;
      const ends = [...g.querySelectorAll<HTMLElement>("[data-wire-end]")].map(
        (el) => {
          const r = at(el);
          return { x: r.x + r.w + 16, y: r.y + r.h / 2 };
        },
      );
      const bend = Math.min(
        160,
        Math.max(60, (hx - Math.max(...ends.map((e) => e.x))) * 0.9),
      );
      setWires(
        ends.map(({ x, y }) => {
          const sx = Math.round(x * 2) / 2;
          const sy = Math.round(y) + 0.5;
          const ey = Math.round(hy) + 0.5;
          const bx = hx - bend;
          if (Math.abs(sy - ey) < 6) return `M${sx} ${ey}H${hx}`;
          return `M${sx} ${sy}H${bx}C${bx + bend * 0.56} ${sy} ${hx - bend * 0.44} ${ey} ${hx} ${ey}`;
        }),
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(g);
    document.fonts?.ready.then(measure);
    return () => ro.disconnect();
  }, [grid, hub]);
  return wires;
}

const NET_WORTH = 124977.2;

/** Index of each row's first chip in the overall 40ms chip stagger. */
const ROW_START = ROWS.map((_, r) =>
  ROWS.slice(0, r).reduce((n, x) => n + x.items.length, 0),
);

const LINES = ["Every account.", "One picture."].map((line, li, all) => {
  const start = all.slice(0, li).reduce((n, l) => n + l.split(" ").length, 0);
  return {
    line,
    words: line
      .split(" ")
      .map((w, wi, arr) => ({
        w: wi < arr.length - 1 ? `${w} ` : w,
        idx: start + wi,
      })),
  };
});

function Img({
  src,
  size,
  className,
}: {
  src: string;
  size: number;
  className?: string;
}) {
  return (
    <img
      src={src}
      alt=""
      aria-hidden
      width={size}
      height={size}
      loading="lazy"
      decoding="async"
      draggable={false}
      className={cn("shrink-0 object-cover", className)}
      style={{ width: size, height: size }}
    />
  );
}

/** H2 word reveal: rise + fade only (no filter pass). */
function Headline() {
  const ref = useRef<HTMLHeadingElement>(null);
  const seen = useInView(ref, ONCE);
  return (
    <h2
      ref={ref}
      aria-label="Every account. One picture."
      className="font-display text-[48px] leading-[0.98] font-normal tracking-[-0.021em] text-[#F4F2EE] sm:text-[clamp(56px,5vw,72px)]"
    >
      {LINES.map(({ line, words }) => (
        <span key={line} aria-hidden className="block">
          {words.map(({ w, idx }) => (
            <span
              key={idx}
              className="-mb-[0.12em] inline-block overflow-hidden pb-[0.12em] align-bottom"
            >
              <motion.span
                className="inline-block whitespace-pre"
                initial={{ y: "0.6em", opacity: 0 }}
                animate={seen ? { y: 0, opacity: 1 } : undefined}
                transition={{ duration: 0.8, ease: EASE, delay: idx * 0.07 }}
              >
                {w}
              </motion.span>
            </span>
          ))}
        </span>
      ))}
    </h2>
  );
}

/** A connector you can pick (step 1): picking it lights its row's wire and sends a pulse into the hub. */
function Chip({
  c,
  hot,
  picked,
  onPick,
  onHot,
}: {
  c: Connector;
  hot: boolean;
  picked: boolean;
  onPick: () => void;
  onHot: (on: boolean) => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={picked}
      onClick={onPick}
      onPointerEnter={(e) => e.pointerType === "mouse" && onHot(true)}
      onPointerLeave={(e) => e.pointerType === "mouse" && onHot(false)}
      onFocus={(e) => e.currentTarget.matches(":focus-visible") && onHot(true)}
      onBlur={() => onHot(false)}
      className={cn(
        "lp-focus flex h-10 shrink-0 cursor-pointer items-center gap-2 rounded-full border py-1.5 pr-3.5 pl-1.5 transition-colors duration-200",
        picked
          ? "border-[#C69A5B] bg-[#221C16]"
          : hot
            ? "border-[#C69A5B80] bg-[#1E1A17]"
            : "border-[#2A2724] bg-[#1A1816]",
      )}
    >
      {c.img ? (
        <Img src={c.img} size={28} className="rounded-full bg-[#1F1D1B]" />
      ) : (
        <span
          aria-hidden
          className={cn(
            "grid size-7 shrink-0 place-items-center rounded-full border text-[12.88px] leading-none font-semibold",
            c.monoCls,
          )}
          style={{
            color: c.tint,
            backgroundColor: `${c.tint}26`,
            borderColor: `${c.tint}40`,
          }}
        >
          {c.mono}
        </span>
      )}
      <span className="text-[13px] leading-none font-medium whitespace-nowrap text-[#E8E4DD]">
        {c.name}
      </span>
    </button>
  );
}

/** Counts up once, then ticks by a few cents every few seconds like a live balance (only while on screen). */
function NetWorth({ seen, play }: { seen: boolean; play: boolean }) {
  const intRef = useRef<HTMLSpanElement>(null);
  const decRef = useRef<HTMLSpanElement>(null);
  const value = useRef(0);
  const reduce = useReducedMotion();
  const write = (v: number) => {
    value.current = v;
    const [a, b] = v.toFixed(2).split(".");
    if (intRef.current)
      intRef.current.textContent = `$${Number(a).toLocaleString("en-US")}`;
    if (decRef.current) decRef.current.textContent = `.${b}`;
  };
  useEffect(() => {
    if (reduce) return write(NET_WORTH);
    if (!seen) return;
    const c = animate(0, NET_WORTH, {
      duration: 1.5,
      delay: 0.35,
      ease: EASE,
      onUpdate: write,
    });
    return () => c.stop();
  }, [seen, reduce]);
  useEffect(() => {
    if (!seen || !play) return;
    let t = 0;
    let c: ReturnType<typeof animate> | undefined;
    const next = (wait: number) => {
      t = window.setTimeout(() => {
        const from = value.current;
        // a small random step that leans back toward the real total, so it never wanders off
        const to =
          from + (NET_WORTH - from) * 0.3 + (Math.random() - 0.5) * 1.8;
        c = animate(from, to, { duration: 0.8, ease: EASE, onUpdate: write });
        next(2400 + Math.random() * 2600);
      }, wait);
    };
    next(2600);
    return () => {
      clearTimeout(t);
      c?.stop();
    };
  }, [seen, play]);
  return (
    <p
      className="flex items-end font-display text-[44px] leading-none font-normal tabular-nums sm:text-[52px]"
      aria-label="$124,977.20"
    >
      <span ref={intRef} aria-hidden className="text-[#F4F2EE]">
        {reduce ? "$124,977" : "$0"}
      </span>
      <span ref={decRef} aria-hidden className="text-[#6B6862]">
        {reduce ? ".20" : ".00"}
      </span>
    </p>
  );
}

function RightColumn({
  play,
  hot,
  onHot,
}: {
  play: boolean;
  hot: string | null;
  onHot: (chip: string | null) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, ONCE);
  const rise = (delay: number, y = 20) => ({
    initial: { opacity: 0, y },
    animate: seen ? { opacity: 1, y: 0 } : undefined,
    transition: { duration: 0.8, ease: EASE, delay },
  });
  return (
    <div
      ref={ref}
      className="flex w-full max-w-[440px] flex-col gap-3 xl:pt-[60px]"
    >
      <motion.div
        {...rise(0.1, 28)}
        className="flex flex-col gap-3.5 rounded-xl border border-[#3A3229] p-5 sm:p-6"
        style={{
          background:
            "radial-gradient(60% 50% at 85% 10%, rgba(122,82,48,0.333), rgba(122,82,48,0)), #100E0C",
        }}
      >
        <div className="flex items-center justify-between font-mono text-[10px] leading-[1.3] uppercase">
          <span className="tracking-[0.08em] text-[#8C8880]">
            Net worth · all accounts
          </span>
          <span className="flex items-center gap-1.5 tracking-[0.1em] text-[#8FBF8A]">
            <span className="lp-ping size-1.5 rounded-full bg-[#8FBF8A] text-[#8FBF8A]" />
            Live
          </span>
        </div>
        <NetWorth seen={seen} play={play} />
        <div className="flex flex-col gap-2">
          <p className="font-mono text-[10px] leading-[1.3] tracking-[0.1em] text-[#8C8880] uppercase">
            What you hold · top 6 of 9
          </p>
          {HOLDINGS.map((row, r) => (
            <div key={r} className="flex flex-wrap gap-1.5">
              {row.map((h, j) => (
                <motion.span
                  key={h.sym}
                  {...rise(0.45 + (r * 3 + j) * 0.04, 8)}
                  className="flex h-7 items-center gap-1.5 rounded-full border border-[#2A2724] bg-[#1D1B19] py-1 pr-[9px] pl-1"
                >
                  <Img
                    src={h.img}
                    size={20}
                    className="rounded-full bg-white"
                  />
                  <span className="text-[12px] leading-none font-medium text-[#F4F2EE]">
                    {h.sym}
                  </span>
                  <span className="font-mono text-[11px] leading-none text-[#8C8880]">
                    {h.val}
                  </span>
                </motion.span>
              ))}
            </div>
          ))}
        </div>
      </motion.div>

      <motion.div
        {...rise(0.25, 28)}
        className="flex flex-col gap-1 rounded-xl border border-[#2A2724] bg-[#161514] p-5"
      >
        <div className="flex justify-between pb-2">
          <span className="font-mono text-[10px] leading-[1.3] tracking-[0.08em] text-[#8C8880] uppercase">
            Accounts · 4
          </span>
          <Link
            to="/app"
            className="lp-focus text-[12px] leading-[1.25] text-[#E3C79A] hover:underline"
          >
            Manage
          </Link>
        </div>
        {ACCOUNTS.map((a, i) => (
          <motion.div
            key={a.name}
            {...rise(0.5 + i * 0.06, 10)}
            onPointerEnter={(e) => e.pointerType === "mouse" && onHot(a.chip)}
            onPointerLeave={(e) =>
              e.pointerType === "mouse" && hot === a.chip && onHot(null)
            }
            className="relative flex items-center gap-3 py-2"
          >
            <span
              aria-hidden
              className={cn(
                "pointer-events-none absolute -inset-x-2.5 inset-y-0 rounded-lg bg-white/[0.04] transition-opacity duration-200",
                hot === a.chip ? "opacity-100" : "opacity-0",
              )}
            />
            <Img
              src={a.img}
              size={28}
              className="relative rounded-[7px] bg-white"
            />
            <div className="relative flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="truncate text-[13px] leading-4 font-medium text-[#F4F2EE]">
                {a.name}
              </span>
              <span className="truncate text-[11.5px] leading-[14px] text-[#8C8880]">
                {a.sub}
              </span>
            </div>
            <span className="relative font-mono text-[13px] text-[#F4F2EE] tabular-nums">
              {a.val}
            </span>
          </motion.div>
        ))}
      </motion.div>
    </div>
  );
}

function Bottom() {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { once: true, amount: 0.5 });
  const light = (i: number) => ({
    initial: { opacity: 0.25 },
    animate: seen ? { opacity: 1 } : undefined,
    transition: { duration: 0.5, ease: EASE, delay: 0.2 + i * 0.35 },
  });
  return (
    <div
      ref={ref}
      className="flex flex-col items-start gap-6 border-t border-[#2A2724] pt-7 xl:flex-row xl:items-center xl:justify-between"
    >
      <ol className="flex flex-col items-start gap-3 sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-4">
        {STEPS.map((s, i) => (
          <li key={s} className="contents">
            {i > 0 && (
              <motion.span
                {...light(i - 0.5)}
                aria-hidden
                className="hidden sm:flex"
              >
                <ArrowRightIcon size={14} color="#5E5A54" />
              </motion.span>
            )}
            <motion.span {...light(i)} className="flex items-center gap-2.5">
              <span className="relative grid size-6 place-items-center rounded-full border border-[#C69A5B] font-mono text-[11px] leading-none text-[#E3C79A]">
                <motion.span
                  aria-hidden
                  className="absolute inset-0 rounded-full bg-[#C69A5B]"
                  initial={{ opacity: 0, scale: 1 }}
                  animate={
                    seen
                      ? { opacity: [0, 0.35, 0], scale: [1, 1.35, 1] }
                      : undefined
                  }
                  transition={{
                    duration: 0.7,
                    ease: "easeOut",
                    delay: 0.2 + i * 0.35,
                  }}
                />
                <span className="relative">{i + 1}</span>
              </span>
              <span className="text-[14px] leading-[1.2] font-medium text-[#E8E4DD]">
                {s}
              </span>
            </motion.span>
          </li>
        ))}
      </ol>
      <ul className="flex flex-wrap items-center gap-x-7 gap-y-3">
        {TRUST.map(({ Icon, text }) => (
          <li
            key={text}
            className="flex items-center gap-2 text-[13px] leading-4 text-[#8C8880]"
          >
            <Icon size={16} color="#C69A5B" aria-hidden />
            {text}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** easeInOutCubic: the spark speeds up off the chip and settles into the hub. */
const easeInOut = (t: number) =>
  t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;

/**
 * Ambient pulses: a small HTML spark per wire, moved by a transform animation through points sampled along the wire.
 * Transform + opacity keyframes run on the compositor, so neither the SVG wires nor the page repaint while they loop
 * (stroke-dashoffset or offset-distance would run on the main thread every frame). Mounted only while in view.
 */
function Sparks({ wires }: { wires: string[] }) {
  const ref = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();
  useEffect(() => {
    const box = ref.current;
    if (!box || reduce) return;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("style", "position:absolute;width:0;height:0;overflow:hidden");
    document.body.appendChild(svg);
    const travel = PULSE.travel / PULSE.every;
    const N = 28;
    const anims = wires.map((d, r) => {
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
      const len = path.getTotalLength();
      const frames: Keyframe[] = [];
      for (let i = 0; i <= N; i++) {
        const u = i / N;
        const at = easeInOut(u) * len;
        const p = path.getPointAtLength(at);
        const q = path.getPointAtLength(Math.min(len, at + 1));
        const o = path.getPointAtLength(Math.max(0, at - 1));
        const angle = (Math.atan2(q.y - o.y, q.x - o.x) * 180) / Math.PI;
        const t = u * travel;
        frames.push({
          offset: t,
          transform: `translate(${p.x}px, ${p.y}px) rotate(${angle}deg)`,
          opacity: t < 0.04 ? t / 0.04 : t > 0.29 ? Math.max(0, (travel - t) / (travel - 0.29)) : 1,
        });
      }
      frames.push({ offset: 1, transform: frames[frames.length - 1].transform, opacity: 0 });
      return box.children[r]?.animate(frames, {
        duration: PULSE.every * 1000,
        delay: (PULSE.start + r * PULSE.gap) * 1000,
        iterations: Infinity,
        fill: "backwards",
      });
    });
    svg.remove();
    return () => anims.forEach((x) => x?.cancel());
  }, [wires, reduce]);
  return (
    <div
      ref={ref}
      aria-hidden
      className="pointer-events-none absolute inset-0 hidden xl:block"
    >
      {wires.map((_, r) => (
        <span key={r} className="cn-pulse" />
      ))}
    </div>
  );
}

/** A short bright dash riding the wire; motion draws it from pathLength/pathOffset (stroke-dash only). */
const DASH = { pathLength: 0.06, pathSpacing: 2 } as const;
const SPARK = {
  stroke: "#F6E6C6",
  strokeWidth: 2,
  strokeLinecap: "round",
} as const;

/**
 * One row's wire: the drawn line, a brighter copy that fades in while the row is lit and a one-off pulse each time
 * `fire` ticks up (the ambient loop pulse lives outside the SVG, see Connect).
 */
function Wire({
  d,
  r,
  seen,
  lit,
  fire,
}: {
  d: string;
  r: number;
  seen: boolean;
  lit: boolean;
  fire: number;
}) {
  const reduce = useReducedMotion();
  const offset = useMotionValue(-0.1);
  const opacity = useMotionValue(0);
  useEffect(() => {
    if (!fire || reduce) return;
    const a = animate(offset, [-DASH.pathLength, 1], {
      duration: 0.85,
      ease: [0.4, 0, 0.2, 1],
    });
    const b = animate(opacity, [0, 1, 1, 0], {
      duration: 0.85,
      times: [0, 0.1, 0.85, 1],
    });
    return () => {
      a.stop();
      b.stop();
    };
  }, [fire, reduce, offset, opacity]);
  return (
    <>
      <motion.path
        d={d}
        stroke="#C69A5B99"
        strokeWidth={1.25}
        initial={{ pathLength: 0 }}
        animate={seen ? { pathLength: 1 } : undefined}
        transition={{ duration: 1, ease: "easeInOut", delay: 0.8 + r * 0.06 }}
      />
      <motion.path
        d={d}
        stroke="#E3C79A"
        strokeWidth={1.5}
        initial={false}
        animate={{ opacity: lit ? 0.9 : 0 }}
        transition={{ duration: reduce ? 0 : 0.3 }}
      />
      <motion.path
        d={d}
        {...SPARK}
        initial={DASH}
        style={{ pathOffset: offset, opacity }}
      />
    </>
  );
}

/** Step 1 · Connect (Pen pYDf1): every connector wires into one net worth. */
export function Connect() {
  const rowsRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const hubRef = useRef<HTMLSpanElement>(null);
  const seen = useInView(rowsRef, ONCE);
  const wires = useWires(gridRef, hubRef);
  const { ref: playRef, play } = usePlaying<HTMLElement>();

  /** hot = connector under the pointer / keyboard focus (or the account row it feeds); picked = tapped on. */
  const [hot, setHot] = useState<string | null>(null);
  const [picked, setPicked] = useState<ReadonlySet<string>>(() => new Set());
  const [fire, setFire] = useState(() => ROWS.map(() => 0));
  const pulse = (name: string) => {
    const r = rowOf(name);
    setFire((f) => f.map((n, k) => (k === r ? n + 1 : n)));
  };
  const heat = (name: string | null) => {
    if (name && name !== hot) pulse(name);
    setHot(name);
  };
  const pick = (name: string) => {
    const next = new Set(picked);
    if (next.has(name)) next.delete(name);
    else {
      next.add(name);
      pulse(name);
    }
    setPicked(next);
  };
  const hotRow = hot ? rowOf(hot) : -1;
  const litRows = ROWS.map(
    (row, r) => r === hotRow || row.items.some((c) => picked.has(c.name)),
  );

  return (
    <section
      ref={playRef}
      id="how"
      aria-label="Connect every account"
      className={cn(
        "relative scroll-mt-20 overflow-hidden bg-[#121110]",
        !play && "lp-paused",
      )}
      style={{
        backgroundImage:
          "radial-gradient(45% 45% at 80% 45%, rgba(122,82,48,0.25), rgba(122,82,48,0))",
      }}
    >
      <div className="relative mx-auto flex max-w-[1440px] flex-col gap-12 px-4 pt-[clamp(72px,7.8vw,112px)] pb-[clamp(64px,6.7vw,96px)] sm:px-10 lg:gap-16 lg:px-16">
        <div
          ref={gridRef}
          className="relative grid gap-12 lg:grid-cols-[minmax(0,1fr)_440px] xl:h-[590px] xl:grid-cols-[minmax(0,1fr)_172px_440px] xl:gap-0"
        >
          {wires.length > 0 && (
            <svg
              aria-hidden
              className="pointer-events-none absolute inset-0 hidden size-full overflow-visible xl:block"
              fill="none"
            >
              {wires.map((d, r) => (
                <Wire
                  key={r}
                  d={d}
                  r={r}
                  seen={seen}
                  lit={litRows[r]}
                  fire={fire[r]}
                />
              ))}
            </svg>
          )}
          {wires.length > 0 && play && seen && <Sparks wires={wires} />}
          <div className="relative flex flex-col gap-12 xl:block">
            <motion.div
              className="flex max-w-[640px] flex-col gap-5"
              initial={{ opacity: 0 }}
              whileInView={{ opacity: 1 }}
              viewport={ONCE}
              transition={{ duration: 0.6 }}
            >
              <p className="font-mono text-[11px] leading-[1.3] tracking-[0.18em] text-[#C69A5B] uppercase">
                Step 1 · Connect
              </p>
              <Headline />
              <p className="text-[17px] leading-[1.2] text-[#8C8880] sm:text-[18px]">
                14 free connectors. Set up in a minute.
              </p>
            </motion.div>

            <div
              ref={rowsRef}
              className="flex flex-col gap-8 xl:absolute xl:inset-x-0 xl:top-[285px] xl:gap-[45px]"
            >
              {ROWS.map((row, r) => (
                <div key={row.label} className="flex flex-col gap-3">
                  <p className="font-mono text-[10px] leading-[1.3] tracking-[0.12em] text-[#6B6862] uppercase">
                    {row.label}
                  </p>
                  <div className="flex flex-wrap items-center gap-2 xl:flex-nowrap">
                    {row.items.map((c, j) => {
                      const k = ROW_START[r] + j;
                      return (
                        <motion.div
                          key={c.name}
                          data-wire-end={
                            j === row.items.length - 1 ? "" : undefined
                          }
                          initial={{ opacity: 0, x: -24 }}
                          animate={seen ? { opacity: 1, x: 0 } : undefined}
                          transition={{
                            duration: 0.6,
                            ease: EASE,
                            delay: 0.1 + r * 0.08 + k * 0.04,
                          }}
                        >
                          <Chip
                            c={c}
                            hot={hot === c.name}
                            picked={picked.has(c.name)}
                            onPick={() => pick(c.name)}
                            onHot={(on) =>
                              on ? heat(c.name) : hot === c.name && heat(null)
                            }
                          />
                        </motion.div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div aria-hidden className="relative hidden xl:block">
            {/* soft glow that breathes under the hub, and a ring each time an ambient pulse lands */}
            <span
              className={cn(
                "absolute top-[428.5px] left-[150px] size-6 rounded-full bg-[radial-gradient(closest-side,rgba(227,199,154,0.55),rgba(227,199,154,0))] opacity-0",
                play && seen && "cn-breathe",
              )}
            />
            <span
              className={cn(
                "absolute top-[435.5px] left-[157px] size-2.5 rounded-full border border-[#E3C79A] opacity-0",
                play && seen && "cn-ring",
              )}
            />
            <motion.span
              ref={hubRef}
              className="absolute top-[435.5px] left-[157px] size-2.5 rounded-full bg-[#E3C79A]"
              initial={{ opacity: 0, scale: 1 }}
              animate={seen ? { opacity: 1, scale: [1, 1.4, 1] } : undefined}
              transition={{
                opacity: { duration: 0.2, delay: 1.75 },
                scale: {
                  duration: 0.7,
                  ease: "easeInOut",
                  times: [0, 0.4, 1],
                  delay: 1.8,
                },
              }}
            />
          </div>

          <RightColumn play={play} hot={hot} onHot={heat} />
        </div>

        <Bottom />
      </div>
    </section>
  );
}
