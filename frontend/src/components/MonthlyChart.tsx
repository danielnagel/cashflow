import type { KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  LabelList,
  Legend,
  Line,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type BarShapeProps,
} from 'recharts';
import type { MonthSummary } from '@/lib/api';
import { useFormat } from '@/lib/format';

export type BarKind = 'income' | 'expense';
export type BarSelection = { month: string; kind: BarKind; pending?: boolean };

type Props = {
  data: MonthSummary[];
  selected: BarSelection | null;
  onSelect: (selection: BarSelection) => void;
};

type ChartPoint = {
  month: string;
  income: number;
  expense: number;
  pending_income: number | null;
  pending_expense: number | null;
  diff: number;
  forecast: number | null;
  diffLabel: string;
  complete: boolean;
};

const COLORS: Record<BarKind, string> = { income: 'var(--income)', expense: 'var(--expense)' };
const SERIES = ['income', 'pending_income', 'expense', 'pending_expense', 'diff'];
const PATTERN: Record<BarKind, string> = {
  income: 'pending-income-pattern',
  expense: 'pending-expense-pattern',
};
/** Space between a bar and the pending segment on top of it. */
const SEGMENT_GAP = 2;

export function MonthlyChart({ data, selected, onSelect }: Props) {
  const { t } = useTranslation();
  const format = useFormat();
  const points: ChartPoint[] = data.map((m) => {
    const forecast = m.forecast == null ? null : Number(m.forecast);
    return {
      month: m.month,
      income: Number(m.income),
      expense: Number(m.expense),
      pending_income: m.pending_income == null ? null : Number(m.pending_income),
      pending_expense: m.pending_expense == null ? null : Number(m.pending_expense),
      diff: Number(m.diff),
      forecast,
      diffLabel:
        forecast === null
          ? format.difference(m.diff)
          : `${format.difference(m.diff)} → ${format.difference(forecast)}`,
      complete: m.complete,
    };
  });
  const current = points.find((p) => p.forecast !== null);

  // Every bar is its own button, so it can be clicked, focused and found by screen readers.
  const barShape = (kind: BarKind) =>
    function BarButton(props: BarShapeProps) {
      const point = props.payload as ChartPoint;
      const isSelected = selected?.month === point.month && selected.kind === kind;
      const select = () => {
        onSelect({ month: point.month, kind });
      };
      return (
        <rect
          x={props.x}
          y={props.y}
          width={props.width}
          height={props.height}
          fill={COLORS[kind]}
          fillOpacity={point.complete ? 1 : 0.45}
          stroke={isSelected ? 'var(--foreground)' : 'none'}
          strokeWidth={2}
          role="button"
          tabIndex={0}
          aria-pressed={isSelected}
          aria-label={t(`chart.bar.${kind}`, {
            month: format.month(point.month),
            amount: format.amount(point[kind]),
          })}
          className="cursor-pointer outline-none focus-visible:stroke-ring"
          onClick={select}
          onKeyDown={(event: KeyboardEvent) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              select();
            }
          }}
        />
      );
    };

  // The pending segment sits on the bar, hatched and lighter, and is its own button.
  const pendingShape = (kind: BarKind) =>
    function PendingButton(props: BarShapeProps) {
      const point = props.payload as ChartPoint;
      const value = kind === 'income' ? point.pending_income : point.pending_expense;
      if (!value) {
        return <g />;
      }
      const isSelected =
        selected?.month === point.month && selected.kind === kind && selected.pending === true;
      const select = () => {
        onSelect({ month: point.month, kind, pending: true });
      };
      const height = Math.max(props.height - SEGMENT_GAP, 1);
      return (
        <g
          role="button"
          tabIndex={0}
          aria-pressed={isSelected}
          aria-label={t(`chart.bar.pending_${kind}`, {
            month: format.month(point.month),
            amount: format.amount(value),
          })}
          className="cursor-pointer outline-none"
          onClick={select}
          onKeyDown={(event: KeyboardEvent) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault();
              select();
            }
          }}
        >
          <rect
            x={props.x}
            y={props.y}
            width={props.width}
            height={height}
            fill={COLORS[kind]}
            fillOpacity={0.25}
          />
          <rect
            x={props.x}
            y={props.y}
            width={props.width}
            height={height}
            fill={`url(#${PATTERN[kind]})`}
            stroke={isSelected ? 'var(--foreground)' : COLORS[kind]}
            strokeWidth={isSelected ? 2 : 1}
            strokeDasharray={isSelected ? undefined : '3 2'}
          />
        </g>
      );
    };

  return (
    <div className="h-80 w-full" data-testid="monthly-chart">
      <ResponsiveContainer>
        <ComposedChart data={points} margin={{ top: 24, right: 16, bottom: 0, left: 16 }}>
          <defs>
            {(['income', 'expense'] as const).map((kind) => (
              <pattern
                key={kind}
                id={PATTERN[kind]}
                width={6}
                height={6}
                patternUnits="userSpaceOnUse"
                patternTransform="rotate(45)"
              >
                <line x1={0} y1={0} x2={0} y2={6} stroke={COLORS[kind]} strokeWidth={2} />
              </pattern>
            ))}
          </defs>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--border)" />
          <XAxis
            dataKey="month"
            tickFormatter={(month: string) => format.month(month, 'short')}
            stroke="var(--muted-foreground)"
          />
          <YAxis
            tickFormatter={(value: number) => format.difference(value)}
            stroke="var(--muted-foreground)"
            width={80}
          />
          <ReferenceLine y={0} stroke="var(--muted-foreground)" />
          <Tooltip
            cursor={{ fill: 'var(--muted)', opacity: 0.5 }}
            labelFormatter={(month) => (typeof month === 'string' ? format.month(month) : '')}
            formatter={(value) => format.amount(Number(value))}
            contentStyle={{ background: 'var(--popover)', borderColor: 'var(--border)' }}
            itemSorter={(item) => SERIES.indexOf(String(item.dataKey))}
          />
          <Legend itemSorter={null} />
          <Bar
            dataKey="income"
            stackId="income"
            name={t('chart.income')}
            fill={COLORS.income}
            shape={barShape('income')}
            isAnimationActive={false}
          />
          {current && (
            <Bar
              dataKey="pending_income"
              stackId="income"
              name={t('chart.pendingIncome')}
              fill={`url(#${PATTERN.income})`}
              shape={pendingShape('income')}
              isAnimationActive={false}
            />
          )}
          <Bar
            dataKey="expense"
            stackId="expense"
            name={t('chart.expense')}
            fill={COLORS.expense}
            shape={barShape('expense')}
            isAnimationActive={false}
          />
          {current && (
            <Bar
              dataKey="pending_expense"
              stackId="expense"
              name={t('chart.pendingExpense')}
              fill={`url(#${PATTERN.expense})`}
              shape={pendingShape('expense')}
              isAnimationActive={false}
            />
          )}
          <Line
            dataKey="diff"
            name={t('chart.difference')}
            stroke="var(--foreground)"
            strokeWidth={2}
            dot={{ r: 4, fill: 'var(--foreground)' }}
            isAnimationActive={false}
          >
            <LabelList
              dataKey="diffLabel"
              position="top"
              offset={12}
              fill="var(--foreground)"
              fontSize={12}
              fontWeight={600}
            />
          </Line>
          {current?.forecast != null && (
            <ReferenceLine
              segment={[
                { x: current.month, y: current.diff },
                { x: current.month, y: current.forecast },
              ]}
              stroke="var(--foreground)"
              strokeWidth={2}
              strokeDasharray="4 4"
              ifOverflow="extendDomain"
            />
          )}
          {current?.forecast != null && (
            <ReferenceDot
              x={current.month}
              y={current.forecast}
              r={4}
              fill="var(--background)"
              stroke="var(--foreground)"
              strokeWidth={2}
              ifOverflow="extendDomain"
            />
          )}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
