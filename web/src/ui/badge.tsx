import { cva, type VariantProps } from 'class-variance-authority';
import { cn } from '../lib/utils';

const badgeVariants = cva(
  'inline-flex items-center gap-1 rounded-[var(--radius-pill)] px-2 py-0.5 text-[11px] font-medium',
  {
    variants: {
      tone: {
        neutral: 'bg-[var(--surface-muted)] text-[var(--ink-soft)]',
        accent: 'bg-[var(--accent-soft)] text-[var(--accent-ink)]',
        ok: 'bg-[var(--ok-soft)] text-[var(--ok-ink)]',
        warn: 'bg-[var(--warn-soft)] text-[var(--warn-ink)]',
        danger: 'bg-[var(--danger-soft)] text-[var(--danger-ink)]',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
);

export function Badge({
  className,
  tone,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}
