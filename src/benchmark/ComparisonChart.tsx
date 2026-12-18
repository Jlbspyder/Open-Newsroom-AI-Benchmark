import { useId } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

type Series = { key: string; label: string; color: string }
type Props = {
  title: string; description: string; data: Record<string, string | number | null>[];
  series: Series[]; percent?: boolean; stacked?: boolean
}

export function ComparisonChart({ title, description, data, series, percent = false, stacked = false }: Props) {
  const id = useId().replaceAll(':', '')
  return <figure className="comparison-chart" aria-labelledby={`${id}-title`} aria-describedby={`${id}-description`}>
    <figcaption id={`${id}-title`}>{title}</figcaption>
    <p id={`${id}-description`} className="caption">{description} Use left and right arrow keys in the chart. Plain-English explanations and an expandable data table follow the chart.</p>
    <div className="chart-scroll"><div className="chart-canvas">
      <ResponsiveContainer width="100%" height={320}>
        <BarChart data={data} accessibilityLayer margin={{ top: 16, right: 18, left: 0, bottom: 12 }}>
          <defs>{series.map((s, index) => <pattern key={s.key} id={`${id}-${index}`} width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill={s.color} />{index % 2 === 1 && <path d="M0 8L8 0" stroke="white" strokeWidth="2" opacity="0.65" />}</pattern>)}</defs>
          <CartesianGrid stroke="#d9d8d0" vertical={false} />
          <XAxis dataKey="label" tick={{ fill: '#50504b', fontSize: 14 }} interval={0} height={55} />
          <YAxis domain={percent ? [0, 100] : [0, 'auto']} allowDecimals={percent} unit={percent ? '%' : undefined} tick={{ fill: '#50504b', fontSize: 14 }} />
          <Tooltip formatter={(value, _name, item) => <span className="chart-tooltip-value">{value == null ? 'N/A' : `${Number(value).toFixed(percent ? 1 : 0)}${percent ? '%' : ''}`}<span>{item.payload?.[`${String(item.dataKey)}Explanation`]}</span></span>} />
          <Legend wrapperStyle={{ fontSize: 14 }} />
          {series.map((s, index) => <Bar key={s.key} dataKey={s.key} name={s.label} fill={`url(#${id}-${index})`} stackId={stacked ? 'total' : undefined} isAnimationActive={false} maxBarSize={64} />)}
        </BarChart>
      </ResponsiveContainer>
    </div></div>
  </figure>
}
