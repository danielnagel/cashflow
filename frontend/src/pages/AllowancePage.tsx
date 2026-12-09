import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { BudgetAnchor } from '@/lib/api';
import { expectedSource } from '@/lib/expected';
import { useFormat } from '@/lib/format';
import { useAllowance, useSetBudgetAnchor } from '@/lib/queries';
import { amountClass } from '@/lib/utils';

const ANCHORS: BudgetAnchor[] = ['none', 'salary', 'deposit'];

/** `YYYY-MM-DD` shifted by whole days. */
function shiftDay(day: string, days: number): string {
  const [year = 0, month = 1, date = 1] = day.split('-').map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, date + days));
  return shifted.toISOString().slice(0, 10);
}

type Props = { accountId: string; anchor: BudgetAnchor };

/** What is left to spend in the budget month and per week. */
export function AllowancePage({ accountId, anchor }: Props) {
  const { t } = useTranslation();
  const format = useFormat();
  const [day, setDay] = useState<string | undefined>(undefined);
  const allowance = useAllowance(accountId, day);
  const setAnchor = useSetBudgetAnchor(accountId);
  const data = allowance.data;

  const tile = (
    key: 'available' | 'spent' | 'remaining' | 'weekly' | 'spentThisWeek',
    value: string | null | undefined,
    hint?: string,
  ) => (
    <div className="flex flex-col gap-1 rounded-md border p-4" data-testid={`allowance-${key}`}>
      <span className="text-sm text-muted-foreground">{t(`allowance.${key}`)}</span>
      <span className="text-2xl font-semibold tabular-nums">
        {value == null ? '–' : format.amount(value)}
      </span>
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </div>
  );

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="budget-anchor">{t('allowance.anchor')}</Label>
          <select
            id="budget-anchor"
            className="h-9 rounded-md border bg-background px-3 text-sm"
            value={anchor}
            disabled={setAnchor.isPending}
            onChange={(event) => {
              setDay(undefined);
              setAnchor.mutate(event.target.value as BudgetAnchor);
            }}
          >
            {ANCHORS.map((option) => (
              <option key={option} value={option}>
                {t(`allowance.anchors.${option}`)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {!data ? (
        <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
      ) : data.anchor === 'none' ? (
        <p className="text-muted-foreground">{t('allowance.noAnchor')}</p>
      ) : data.start === null || data.end === null ? (
        <p className="text-muted-foreground">{t('allowance.noAnchorIncome')}</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="mr-auto text-lg font-semibold" data-testid="budget-month">
              {t(data.end_estimated ? 'allowance.monthEstimated' : 'allowance.month', {
                start: format.date(data.start),
                end: format.date(data.end),
              })}
            </h2>
            <Button
              variant="outline"
              size="icon"
              aria-label={t('allowance.previous')}
              onClick={() => {
                if (data.start) {
                  setDay(shiftDay(data.start, -1));
                }
              }}
            >
              <ChevronLeft />
            </Button>
            <Button
              variant="outline"
              size="icon"
              aria-label={t('allowance.next')}
              disabled={day === undefined || data.end >= data.today}
              onClick={() => {
                if (data.end) {
                  const next = shiftDay(data.end, 1);
                  setDay(next >= data.today ? undefined : next);
                }
              }}
            >
              <ChevronRight />
            </Button>
            <Button
              variant="outline"
              disabled={day === undefined}
              onClick={() => {
                setDay(undefined);
              }}
            >
              {t('overview.today')}
            </Button>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {tile(
              'available',
              data.available,
              t('allowance.availableHint', {
                carried: format.amount(data.carried_over ?? 0),
                income: format.amount(data.fixed_income ?? 0),
                expense: format.amount(data.fixed_expense ?? 0),
              }),
            )}
            {tile('spent', data.spent)}
            {tile('remaining', data.remaining)}
            {tile(
              'weekly',
              data.weekly,
              data.days_left ? t('allowance.daysLeft', { count: data.days_left }) : undefined,
            )}
            {tile('spentThisWeek', data.spent_this_week)}
          </div>

          {data.expected.length > 0 && (
            <section aria-label={t('allowance.expected')} className="flex flex-col gap-2">
              <h3 className="font-semibold">{t('allowance.expected')}</h3>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t('transactions.counterparty')}</TableHead>
                    <TableHead className="text-right">{t('transactions.amount')}</TableHead>
                    <TableHead>{t('expected.date')}</TableHead>
                    <TableHead>{t('fixvar.label')}</TableHead>
                    <TableHead>{t('expected.source')}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.expected.map((item) => (
                    <TableRow key={`${item.date}-${item.counterparty_name}-${item.amount}`}>
                      <TableCell className="font-medium">{item.counterparty_name}</TableCell>
                      <TableCell className={amountClass(item.amount)}>
                        {format.amount(item.amount)}
                      </TableCell>
                      <TableCell>{format.date(item.date)}</TableCell>
                      <TableCell>{t(item.fixed ? 'fixvar.fixed' : 'fixvar.variable')}</TableCell>
                      <TableCell className="text-muted-foreground">
                        {t(`expected.${expectedSource(item)}`)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </section>
          )}

          {data.non_monthly.length > 0 && (
            <section aria-label={t('allowance.nonMonthly')} className="flex flex-col gap-2">
              <h3 className="font-semibold">{t('allowance.nonMonthly')}</h3>
              <p className="text-sm text-muted-foreground">{t('allowance.nonMonthlyHint')}</p>
              <Table>
                <TableBody>
                  {data.non_monthly.map((item) => (
                    <TableRow key={`${item.counterparty_name}-${item.next_due}`}>
                      <TableCell className="font-medium">{item.counterparty_name}</TableCell>
                      <TableCell className={amountClass(item.amount)}>
                        {format.amount(item.amount)}
                      </TableCell>
                      <TableCell>{t('allowance.every', { count: item.interval })}</TableCell>
                      <TableCell>
                        {t('allowance.nextDue', { date: format.date(item.next_due) })}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </section>
          )}
        </>
      )}
    </div>
  );
}
