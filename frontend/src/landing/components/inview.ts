import { useRef } from 'react'
import { useInView, useReducedMotion } from 'motion/react'

/**
 * `play` is true while the element is on (or within `margin` of) the screen and reduced motion is off.
 * Use it to start/stop infinite loops so nothing animates offscreen.
 */
export function usePlaying<T extends Element = HTMLDivElement>(margin = '80px') {
  const ref = useRef<T>(null)
  const inView = useInView(ref, { margin: `${margin} 0px ${margin} 0px` as `${number}px ${number}px ${number}px ${number}px` })
  const reduce = useReducedMotion()
  return { ref, play: inView && !reduce, inView }
}
