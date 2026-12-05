import { lazy, type ComponentType } from 'react'

/** A chunk loader that issues one import() and remembers the module once it has resolved. */
export type Loader<M> = (() => Promise<M>) & { peek: () => M | undefined }

export function loader<M>(load: () => Promise<M>): Loader<M> {
  let mod: M | undefined
  let pending: Promise<M> | undefined
  const fn = () =>
    (pending ??= load().then(
      (m) => (mod = m),
      (e: unknown) => {
        pending = undefined
        throw e
      },
    ))
  return Object.assign(fn, { peek: () => mod })
}

/**
 * React.lazy over a Loader. When the module is already in (preloaded before the first render, or a prefetch that
 * finished), the component renders synchronously instead of suspending: React.lazy reads a thenable whose then()
 * calls back at once. That skips the Suspense fallback, and with it React's ~300 ms reveal throttle per level.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function lazyFrom<M, T extends ComponentType<any>>(load: Loader<M>, pick: (m: M) => T) {
  return lazy<T>(() => {
    const m = load.peek()
    if (m !== undefined) {
      const ready = { default: pick(m) }
      return { then: (resolve: (v: { default: T }) => void) => resolve(ready) } as unknown as Promise<{ default: T }>
    }
    return load().then((mod) => ({ default: pick(mod) }))
  })
}
