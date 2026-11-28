import { Monitor, Moon, Sun } from 'lucide-react';
import { useTheme, type ThemeMode } from '../theme';
import { Button } from './button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from './dropdown-menu';
import { cn } from '../lib/utils';

const OPTIONS: Array<{ value: ThemeMode; label: string; icon: React.ReactNode }> = [
  { value: 'light', label: '浅色', icon: <Sun size={14} /> },
  { value: 'dark', label: '深色', icon: <Moon size={14} /> },
  { value: 'system', label: '跟随系统', icon: <Monitor size={14} /> },
];

export function ThemeToggle({ className }: { className?: string }) {
  const { mode, dark, setMode } = useTheme();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className={cn('text-[var(--ink-muted)]', className)}
          aria-label={`切换主题（当前：${OPTIONS.find((item) => item.value === mode)?.label}）`}
        >
          {dark ? <Moon size={16} /> : <Sun size={16} />}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel>主题</DropdownMenuLabel>
        {OPTIONS.map((option) => (
          <DropdownMenuItem
            key={option.value}
            onSelect={() => setMode(option.value)}
            className={mode === option.value ? 'text-[var(--accent-ink)]' : undefined}
          >
            {option.icon}
            {option.label}
            {mode === option.value ? (
              <span className="ml-auto text-[11px]">当前</span>
            ) : null}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
