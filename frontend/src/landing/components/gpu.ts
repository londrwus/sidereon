let softwareGl: boolean | null = null
/**
 * True when WebGL runs on a software rasterizer (SwiftShader, llvmpipe, WARP: no GPU, blocklisted driver). There
 * the compositor is software too: every animated frame of a full-bleed shader or a looping layer costs tens of ms of
 * CPU, so shaders draw one still frame and decorative CSS loops stay paused. Cached after the first call.
 */
export function isSoftwareGl(): boolean {
  if (softwareGl !== null) return softwareGl
  softwareGl = false
  try {
    const canvas = document.createElement('canvas')
    const fast = canvas.getContext('webgl', { failIfMajorPerformanceCaveat: true })
    if (!fast) {
      // no context at all is not "slow" (the shader shows its CSS fallback anyway); only a caveat-only context is
      softwareGl = !!document.createElement('canvas').getContext('webgl')
      return softwareGl
    }
    const info = fast.getExtension('WEBGL_debug_renderer_info')
    const renderer = String(fast.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : fast.RENDERER) ?? '')
    softwareGl = /swiftshader|llvmpipe|softpipe|software|microsoft basic render/i.test(renderer)
    fast.getExtension('WEBGL_lose_context')?.loseContext()
  } catch {
    softwareGl = false
  }
  return softwareGl
}
