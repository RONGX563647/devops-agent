interface MetricCardProps {
  label: string;
  value: string | number | null;
  hint?: string;
  tone?: 'default' | 'good' | 'bad';
  /** 右上角徽标，例如样本不足提示。 */
  badge?: string;
}

export function MetricCard({ label, value, hint, tone = 'default', badge }: MetricCardProps) {
  // 六位以上的计数必须带千分位：13841251 与 13841 在扫读时几乎一样长，
  // 靠分隔符才能一眼分出量级。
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
