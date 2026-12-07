interface MetricCardProps {
  label: string;
  value: string | number | null;
  hint?: string;
  tone?: 'default' | 'good' | 'bad';
  badge?: string;
}

export function MetricCard({ label, value, hint, tone = 'default', badge }: MetricCardProps) {
  const display =
    value === null || value === undefined
      ? '—'
      : typeof value === 'number'
        ? value.toLocaleString('zh-CN')
        : value;
  return (
    <div className={`metric-card tone-${tone}`}>
      {badge && <span className="metric-badge">{badge}</span>}
      <div className="metric-label">{label}</div>
      <div className="metric-value">{display}</div>
      {hint && <div className="metric-hint">{hint}</div>}
    </div>
  );
}
