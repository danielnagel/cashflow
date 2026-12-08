import { useTranslation } from 'react-i18next';
import type { BarKind } from '@/components/MonthlyChart';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { ExpectedItem } from '@/lib/api';
import { expectedSource } from '@/lib/expected';
import { useFormat } from '@/lib/format';
import { amountClass } from '@/lib/utils';

type Props = { month: string; kind: BarKind; items: ExpectedItem[] };

/** What is still expected in the current month, for income or expenses. */
export function PendingItems({ month, kind, items }: Props) {
  const { t } = useTranslation();
  const format = useFormat();
  const shown = items.filter((i) =>
    kind === 'income' ? Number(i.amount) > 0 : Number(i.amount) < 0,
  );
  const title = t(`overview.detail.pending_${kind}`, { month: format.month(month) });

  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t('transactions.counterparty')}</TableHead>
            <TableHead className="text-right">{t('transactions.amount')}</TableHead>
            <TableHead>{t('expected.date')}</TableHead>
            <TableHead>{t('expected.source')}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {shown.map((item) => (
            <TableRow key={`${item.date}-${item.counterparty_name}-${item.amount}`}>
              <TableCell className="font-medium">{item.counterparty_name}</TableCell>
              <TableCell className={amountClass(item.amount)}>
                {format.amount(item.amount)}
              </TableCell>
              <TableCell>{format.date(item.date)}</TableCell>
              <TableCell className="text-muted-foreground">
                {t(`expected.${expectedSource(item)}`)}
              </TableCell>
            </TableRow>
          ))}
          {shown.length === 0 && (
            <TableRow>
              <TableCell colSpan={4} className="text-muted-foreground">
                {t('transactions.empty')}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </section>
  );
}
