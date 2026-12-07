import { useBackend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

export function DataSourceBadge({ className }: { className?: string }) {
  const mode = useBackend((s) => s.mode)
  const fallbacks = useBackend((s) => s.fallbacks)
  if (mode === 'checking') return null
  const offline = mode === 'offline'
  if (!offline && !fallbacks.length) return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className={cn('m-fade-in eyebrow inline-flex cursor-default items-center gap-1.5 whitespace-nowrap rounded-md border border-[#4A3A22] bg-[#1C1915] px-2 py-1 text-[9.5px] text-gold-light', className)}>
          <span className="size-1.5 rounded-full bg-gold" />
          {offline ? 'Demo data' : 'Partial demo'}
        </span>
      </TooltipTrigger>
      <TooltipContent side="bottom" className="max-w-64 text-xs">
        {offline
          ? 'The Sidereon backend is not reachable, so you are seeing realistic demo data computed in your browser. It reconnects automatically.'
          : `These parts use demo data because the backend has not answered yet: ${fallbacks.join(', ')}.`}
      </TooltipContent>
    </Tooltip>
  )
}
