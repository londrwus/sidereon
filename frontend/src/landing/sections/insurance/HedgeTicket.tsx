import { useRef, type ReactNode } from "react";
import { motion, useInView, useReducedMotion } from "motion/react";
import { ArrowRightIcon, XIcon } from "@phosphor-icons/react";
import { cn } from "@/lib/utils";
import { EASE } from "../../components/utils";
import { OPTIONS } from "./options";
import { Num, Thumb, VIEWPORT, usd } from "./shared";

/*
 * The app's hedge ticket (components/HedgeTicket.tsx) for the option picked in the table (AI bubble burst in 2026
 * until a row is clicked), rebuilt as markup and trimmed to its core (pay / get, each outcome, connect) so it matches
 * the table's height beside it. A new pick counts the numbers and bars over from the ones on screen.
 */
const signed = (v: number) => `${v < 0 ? "−" : "+"}${usd(Math.abs(v))}`;

function Mono({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "font-mono text-[10px] leading-[1.2] tracking-[0.1em] text-[#8C8880] uppercase",
        className,
      )}
    >
      {children}
    </div>
  );
}

function OutcomeBar({
  v,
  max,
  dim,
  run,
  delay,
}: {
  v: number;
  max: number;
  dim?: boolean;
  run: boolean;
  delay: number;
}) {
  const reduce = useReducedMotion();
  const down = v < 0;
  const color = down
    ? dim
      ? "#9A5341"
      : "#D9775C"
    : dim
      ? "#5F8A5B"
      : "#8FBF8A";
  const text = down
    ? dim
      ? "text-[#C98A72]"
      : "text-[#D9775C]"
    : dim
      ? "text-[#A9C9A5]"
      : "text-[#8FBF8A]";
  return (
    <>
      <div className="relative h-2.5 overflow-hidden rounded-[3px] bg-[#1F1D1B]">
        <motion.div
          className="absolute inset-0 origin-left rounded-[3px]"
          style={{ background: color }}
          initial={{ scaleX: reduce ? Math.abs(v) / max : 0 }}
          animate={run ? { scaleX: Math.abs(v) / max } : undefined}
          transition={{ duration: 0.7, delay, ease: EASE }}
        />
      </div>
      <div
        className={cn(
          "text-right font-mono text-[11.5px] whitespace-nowrap",
          text,
        )}
      >
        {dim ? "Protected" : "Without"}{" "}
        <Num run={run} to={v} delay={delay} duration={0.7} format={signed} />
      </div>
    </>
  );
}

/** `pick` indexes OPTIONS; `picked` turns true on the first click, so later picks skip the entrance delays. */
export function HedgeTicket({
  pick,
  picked,
}: {
  pick: number;
  picked: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const run = useInView(ref, VIEWPORT);
  const reduce = useReducedMotion();
  const o = OPTIONS[pick];
  const t = o.ticket;
  const outcomes = [
    { k: "If it happens", v: t.happens },
    { k: "If it doesn’t", v: t.doesnt },
  ];
  /* the largest amount shown spans the whole track */
  const max = Math.max(...outcomes.flatMap((x) => x.v.map(Math.abs)));
  return (
    <div ref={ref} className="@container h-full">
      <div
        role="img"
        aria-label={`Hedge ticket for ${o.title}: you pay ${usd(t.pay)}, you get ${usd(t.get)} if it happens, connect wallet to protect`}
        className="h-full overflow-hidden rounded-[14px] border border-[#D9D4CB] bg-[#121110] font-sans shadow-[inset_0_0_0_1px_#2A2724]"
      >
        <div aria-hidden className="flex h-full flex-col">
          <div className="relative border-b border-[#221F1C] px-5 pt-5 pb-4 @min-[540px]:px-7 @min-[540px]:pt-6 @min-[540px]:pb-5">
            <span className="absolute top-4 right-4 grid size-9 place-items-center rounded-[10px] border border-[#2A2724] bg-[#1C1B19] text-[#8C8880] @min-[540px]:top-5 @min-[540px]:right-5">
              <XIcon className="size-4" />
            </span>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pr-10 font-mono text-[10.5px] tracking-[0.14em] whitespace-nowrap uppercase">
              <span className="text-[#8C8880]">Protection</span>
              <span className="text-[#C69A5B]">{t.rail}</span>
            </div>
            {/* every option's header sits in the same cell (only the picked one visible), so the ticket keeps the
                tallest one's height and a pick never shifts the page */}
            <div className="mt-3 grid">
              {OPTIONS.map((x, i) => (
                <motion.div
                  key={i === pick ? `${x.title}-on` : x.title}
                  className={cn(
                    "col-start-1 row-start-1 flex items-center gap-3.5 pr-10",
                    i !== pick && "invisible",
                  )}
                  initial={
                    i === pick && picked && !reduce ? { opacity: 0, y: 6 } : false
                  }
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.4, ease: EASE }}
                >
                  <Thumb
                    thumb={x.thumb}
                    size="size-11 @min-[540px]:size-[52px]"
                  />
                  <div className="min-w-0">
                    <div className="font-display text-[21px] leading-[1.15] text-[#F4F2EE] @min-[540px]:text-[23px]">
                      {x.title}
                    </div>
                    <Mono className="mt-1 tracking-[0.08em]">
                      {x.venue} · {x.odds}% likely ·{" "}
                      <span className="whitespace-nowrap">
                        {x.ticket.tail}
                      </span>
                    </Mono>
                  </div>
                </motion.div>
              ))}
            </div>
          </div>

          <div className="flex flex-1 flex-col gap-4 px-5 py-5 @min-[540px]:px-7">
            <div className="flex items-center justify-between gap-3 rounded-[12px] border border-[#5A4128] bg-gradient-to-br from-[#2A1E12] to-[#1A1612] px-4 py-4 @min-[400px]:px-5">
              <div className="min-w-0">
                <Mono className="text-[#A9A49B]">You pay</Mono>
                <div className="mt-1.5 font-display text-[28px] leading-none text-[#F4F2EE] @min-[400px]:text-[30px]">
                  <Num run={run} to={t.pay} delay={0.3} format={usd} />
                </div>
              </div>
              <ArrowRightIcon className="size-4 shrink-0 text-[#A9A49B]" />
              <div className="min-w-0 text-right">
                <Mono className="text-[#A9A49B]">You get if it happens</Mono>
                <div className="mt-1.5 font-display text-[28px] leading-none text-[#E3C79A] @min-[400px]:text-[30px]">
                  <Num run={run} to={t.get} delay={0.38} format={usd} />
                </div>
              </div>
            </div>

            <div className="flex flex-col gap-3">
              <Mono>Your money in each outcome</Mono>
              {outcomes.map((x, gi) => (
                <div
                  key={x.k}
                  className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1.5"
                >
                  <Mono className="col-span-2 tracking-[0.08em]">{x.k}</Mono>
                  <OutcomeBar
                    v={x.v[0]}
                    max={max}
                    run={run}
                    delay={picked ? gi * 0.06 : 0.35 + gi * 0.16}
                  />
                  <OutcomeBar
                    v={x.v[1]}
                    max={max}
                    dim
                    run={run}
                    delay={picked ? 0.04 + gi * 0.06 : 0.43 + gi * 0.16}
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-3 border-t border-[#221F1C] bg-[#0F0E0D] px-5 py-3.5 @min-[540px]:px-7">
            <div className="flex gap-2 @min-[540px]:justify-end">
              <span className="grid h-11 shrink-0 place-items-center rounded-[8px] border border-[#34312E] bg-[#2A2826] px-5 text-[14px] font-medium text-[#D6D1C9]">
                Not now
              </span>
              <span
                className="relative grid h-11 min-w-0 flex-1 place-items-center overflow-hidden rounded-[8px] border border-[#4A3118] px-4 text-center text-[14px] font-medium text-[#FBF3E4] shadow-[inset_0_1px_0_rgba(255,230,190,0.28),0_1px_2px_rgba(0,0,0,0.25)] @min-[540px]:min-w-[260px] @min-[540px]:flex-none"
                style={{
                  background: "linear-gradient(180deg, #8A5E34, #6A4626)",
                }}
              >
                {run && <span className="lp-metal-sheen" />}
                <span className="relative">Connect wallet to protect</span>
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
