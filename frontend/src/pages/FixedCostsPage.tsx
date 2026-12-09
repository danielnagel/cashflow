import { useTranslation } from 'react-i18next';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { FixedCost } from '@/lib/api';
import { useFormat } from '@/lib/format';
import { useFixedCosts } from '@/lib/queries';
import { amountClass, cn } from '@/lib/utils';

/** The fixed income and expenses that currently apply, and what is left of them per month. */
export function FixedCostsPage({ accountId }: { accountId: string }) {
  const { t } = useTranslation();
  const format = useFormat();
  const costs = useFixedCosts(accountId);

  if (!costs.data) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>;
  }
  const { income, expense, difference, items } = costs.data;

  const tile = (key: 'income' | 'expense' | 'difference', value: string, signed = false) => (
    <div className="flex flex-col gap-1 rounded-md border p-4" data-testid={`fixed-${key}`}>
      <span className="text-sm text-muted-foreground">{t(`fixedCosts.${key}`)}</span>
      <span
        className={cn(
          'text-2xl font-semibold tabular-nums',
          signed && (Number(value) < 0 ? 'text-expense' : 'text-income'),
        )}
      >
        {format.amount(value)}
      </span>
    </div>
  );

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-lg font-semibold">{t('fixedCosts.title')}</h2>
        <p className="text-sm text-muted-foreground">{t('fixedCosts.description')}</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        {tile('income', income)}
        {tile('expense', expense)}
        {tile('difference', difference, true)}
      </div>
      {items.length === 0 ? (
        <p className="text-muted-foreground">{t('fixedCosts.none')}</p>
      ) : (
        <>
          <CostTable
            title={t('fixedCosts.incomeList')}
            items={items.filter((i) => Number(i.monthly) > 0)}
          />
          <CostTable
            title={t('fixedCosts.expenseList')}
            items={items.filter((i) => Number(i.monthly) < 0)}
          />
        </>
      )}
    </div>
  );
}

function CostTable({ title, items }: { title: string; items: FixedCost[] }) {
  const { t } = useTranslation();
  const format = useFormat();
  if (items.length === 0) {
    return null;
  }
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h3 className="font-semibold">{title}</h3>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t('transactions.counterparty')}</TableHead>
            <TableHead className="text-right">{t('transactions.amount')}</TableHead>
            <TableHead>{t('fixedCosts.interval')}</TableHead>
            <TableHead className="text-right">{t('fixedCosts.monthly')}</TableHead>
            <TableHead>{t('fixedCosts.lastBooking')}</TableHead>
            <TableHead>{t('fixedCosts.nextDue')}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.rule_id}>
              <TableCell className="font-medium">{item.counterparty_name}</TableCell>
              <TableCell className={`text-right ${amountClass(item.amount)}`}>
                {format.amount(item.amount)}
              </TableCell>
              <TableCell>{t('allowance.every', { count: item.interval })}</TableCell>
              <TableCell className={`text-right ${amountClass(item.monthly)}`}>
                {format.amount(item.monthly)}
              </TableCell>
              <TableCell>{format.date(item.last_booking)}</TableCell>
              <TableCell>{format.date(item.next_due)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </section>
  );
}
