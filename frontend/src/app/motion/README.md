# Platform motion (`src/app/motion`)

Design: Pen frame **App motion v1** (`CqdCO` in `sidereon.pen`). `motion.css` is imported once by `AppRoot`.

Rules: animate transform / opacity only (plus stroke-dashoffset for chart lines). One-shot on mount, never on a
background refresh (same React keys = no replay). Live value changes get only a 600 ms tint flash on the changed
number. The only loops are tiny CSS ones (`Orbit`, `LivePulse`, `.m-tape`), mounted only while needed and paused
offscreen. No glow on hover. Reduced motion: `MotionConfig reducedMotion="user"` + CSS overrides resolve
everything to its end frame.

```ts
import { Enter, Stagger, StaggerItem, Ticker, DrawIn, GrowBar, Reveal, Orbit, LivePulse, SuccessBurst, NavInk,
  enterCls, iVar, EASE, DUR } from '../motion'        // from src/app/screens/* or src/app/components/*
```

## Tokens (`tokens.ts`)

| name | value |
| --- | --- |
| `EASE` / `EASE_CSS` / `--m-ease` | `[0.16, 1, 0.3, 1]` |
| `DUR` (seconds) | `fast .16` · `route .22` · `ui .24` · `sheet .32` · `enter .48` · `data .9` · `flash .6` |
| `STAGGER` / `STAGGER_CAP` | `0.04` s, cap `10` (motion) |
| `CSS_ENTER_CAP` | `12` (CSS lists) |
| `staggerDelay(i, step?, cap?)` | seconds for item i, capped |
| `riseIn` | `<motion.div {...riseIn} />` one-shot fade + rise |
| `popMotion`, `sheetMotion(side)` | spreads for motion dialogs / drawers inside `AnimatePresence` |

## Entrances

```tsx
<Enter once="home-hero" className="...">...</Enter>                  // one element, fade + rise 12px, 480ms
<Stagger once="home" className="grid gap-4">                        // plain div, orders its items
  {kpis.map((k, i) => <StaggerItem key={k.id} i={i}>...</StaggerItem>)}   // delay = min(i, 10) * 40ms
</Stagger>
<Stagger delay={0.12}>...</Stagger>                                   // later group (absolute delay, seconds)
```

- `once` = play only on the first mount of that key this session (revisits render static; the route rise still plays).
- Items that mount > 700 ms after their `Stagger` (load more, refresh) render static.
- `as` = `'div' | 'section' | 'article' | 'header' | 'li' | 'ul' | 'span' | 'aside' | 'nav'`.
- `useFirstVisit(key)` returns `true` on the first mount of `key` (stable for the component's lifetime).

**Big lists (Markets grid, 300+ cards): CSS only, never motion components per card.**

```tsx
<MarketCard className={cn('...', enterCls(i))} style={iVar(i)} />  // first 12 get .m-enter (40ms steps), rest static
```

## Route change

`RouteTransition` already wraps every screen in `AppRoot` (`Screen`): the new screen rises 8 px + fades in over 220 ms,
the first paint is not animated, nothing remounts. The nav underline:

```tsx
<nav className="relative ...">{links}<NavInk activeKey={pathname} /></nav>  // follows [aria-current="page"], 240ms
```

Drop the links' own static `after:` underline when using it. Props: `selector` (default `[aria-current="page"]`),
`inset` (px, default 8), `className`.

## Numbers

```tsx
<Ticker value={total} format={fmtUsd} flash memoryKey="home-total" className="font-display text-[60px]" />
<BigMoney value={total} />                                  // kit.tsx: counts in, flashes on live change (flash={false} to opt out)
const mv = useCountTo(value, { duration, delay, from, memoryKey }) // MotionValue for custom rendering
useFlash(ref, value)                                        // tint flash on any element when value changes
```

- Text is written by a motion value: zero React renders per frame. `format` must be cheap (create Intl formatters once).
- First mount counts from `value * 0.92` (`from={false}` = no count; `from={n}` = from n). `memoryKey` remembers the last
  value so a revisit counts from it, or not at all if unchanged.
- `flash`: 600 ms green (up) / red (down) tint behind the number after a live change, never on mount.
- kit `useCountUp(value, duration)` now returns a `MotionValue<number>` (render via `useTransform` + `<motion.span>`).

## Charts

```tsx
<DrawIn replayKey={range}>                                   // wrap the chart; series need isAnimationActive={false}
  <ResponsiveContainer>...<Area isAnimationActive={false} .../></ResponsiveContainer>
</DrawIn>
```

- Lines / area strokes draw left to right (stroke-dashoffset, 900 ms), area fills fade in, pie groups sweep 50 deg with
  sectors fading in sequence, bars rise from the baseline (40 ms stagger, capped at 12).
- Custom SVG: `data-draw` on paths to draw, `data-draw-fade` on fills, `data-draw-bar` on bars.
- Plays on mount and when `replayKey` changes (user picked a new range), never on data refresh. Props: `delay`, `duration` (s).

```tsx
<div className="h-1 overflow-hidden rounded-full bg-[#2C2C2C]">
  <GrowBar value={0.62} className="h-full w-full rounded-full bg-gold" />   // scaleX from the left, eases on change
</div>
<GrowBar axis="y" value={h} i={i} className="h-full flex-1 bg-gold" />        // scaleY from the bottom, staggered
```

GrowBar props: `value` 0..1, `axis` `'x' | 'y'`, `i` (stagger index), `delay` (ms). Size it like the full track.
CSS form: `className="m-grow-x"` + `style={{ scale: '0.62 1' }}`. kit `ProbBar` already uses GrowBar.

## Skeleton -> content

```tsx
<Reveal ready={!!data} skeleton={<Shimmer className="h-72" />}>{data && <Chart data={data} />}</Reveal>
```

Same grid cell, 240 ms crossfade, no jump. Data already there at mount (cached revisit) = no animation.
Skeletons are static (kit `Shimmer` no longer pulses). Classes: `.m-fade-in`, `.m-fade-out`.

## Cards, lists, buttons (CSS classes)

| class | effect |
| --- | --- |
| `.m-lift` | hover: `translate: 0 -3px` (240 ms), hover-capable devices only |
| `.m-tint` | hover: bronze border tint `rgba(198,154,91,.4)` |
| `.m-press` | active: `scale: .98` (160 ms) |
| `.m-enter` | fade + rise 12 px, delay `min(--i, 12) * 40ms + --m-delay` |
| `.m-route` | the 220 ms route rise as a class |

They use the individual `translate` / `scale` properties, so they compose with Tailwind `translate-*` utilities.
`<article className="m-lift m-tint m-press ...">`.

## Dialogs, sheets, palette

Radix (shadcn) content: add the class, it overrides the default tw-animate entrance.

```tsx
<DialogContent className="m-pop ...">           // scale .97 -> 1 + fade 240ms, close 160ms
<SheetContent side="right" className="m-sheet ..."> // slides on its axis 320ms, close 200ms (reads data-side)
```

`.m-scrim` = overlay fade. Motion components: `<motion.div {...popMotion} />`, `<motion.aside {...sheetMotion('right')} />`.

## Loading

```tsx
<Orbit />                                     // 1em, gold, two counter-rotating bodies (replaces CircleNotch spinners)
<Orbit size={28} label="Pricing scenarios" />
<button className="btn btn-accent">{busy && <Orbit className="text-current" />} Sign</button>
```

Set the size with `size` (px or CSS length), not `size-*` classes. Mount only while loading. kit buttons' `loading` uses it.

## Success

```tsx
<SuccessBurst title="Hedge executed" detail="3 legs · confirmed in 0.4s" size={56} />
```

Disc pops, check draws, one ring expands and fades, text rises. Plays once on mount.

## Live

```tsx
<LivePulse />                                  // LIVE dot (kit LiveDot uses it); label={null} for the dot alone
const ref = useRef(null); usePauseOffscreen(ref) // adds .is-paused offscreen / on hidden tab
<div ref={ref} className="overflow-hidden"><div className="m-tape flex" style={{ ['--m-tape-dur' as string]: '60s' } as CSSProperties}>{row}{row}</div></div>
```

`.m-tape` translates -50 % (render the row twice), pauses on hover and inside `.is-paused`.
