import type { ReactNode } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

export const TONE = {
  good: '#15803d',
  bad: '#b91c1c',
  warn: '#b45309',
  neutral: '#475569',
  accent: '#3b82f6',
  muted: '#94a3b8',
  grid: '#e5e5e5',
} as const;

interface FigureProps {
  caption: string;
  children?: ReactNode;
  empty?: string;
}

function Figure({ caption, children, empty }: FigureProps) {
  return (
    <figure className="quality-figure">
      {empty ? <p className="muted">{empty}</p> : children}
      <figcaption className="hint">{caption}</figcaption>
    </figure>
  );
}

export interface TrendPoint {
  label: string;
  passRate: number;
  n: number;
}

interface TrendChartProps {
  points: TrendPoint[];
  caption: string;
}

/** 通过率趋势。 */
export function TrendChart({ points, caption }: TrendChartProps) {
  if (points.length < 2) {
    return (
      <Figure
        caption={caption}
        empty={`只有 ${points.length} 个批次，至少需要 2 个才能看趋势。`}
      />
    );
  }
  return (
    <Figure caption={caption}>
      <div className="chart-wrap">
        <ResponsiveContainer width="100%" height={220}>
          <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={TONE.grid} />
            <XAxis dataKey="label" fontSize={11} />
            <YAxis
              domain={[0, 1]}
              fontSize={11}
              tickFormatter={(value: number) => `${Math.round(value * 100)}%`}
            />
            <Tooltip />
            <Line
              type="monotone"
              dataKey="passRate"
              name="通过率"
              stroke={TONE.accent}
              strokeWidth={2}
              dot={{ r: 3 }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Figure>
  );
}
