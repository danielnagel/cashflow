import { useQueryClient } from '@tanstack/react-query';
import { Check, X } from 'lucide-react';
import { Fragment, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import {
  importStatements,
  previewStatements,
  type StatementKind,
  type StatementResult,
} from '@/lib/api';
import { useFormat } from '@/lib/format';
import { keys, useStatements } from '@/lib/queries';
import { amountClass } from '@/lib/utils';

type Row = { file: File; result: StatementResult | null; failed: boolean };

type Props = { accountId: string; accountName: string };

/** Sends one file per request: keeps each request small and shows progress. */
async function eachFile(
  rows: Row[],
  send: (file: File) => Promise<StatementResult[]>,
  update: (index: number, row: Row) => void,
) {
  for (const [index, row] of rows.entries()) {
    try {
      const [result] = await send(row.file);
      update(index, { ...row, result: result ?? null, failed: !result });
    } catch {
      update(index, { ...row, failed: true });
    }
  }
}

export function ImportPage({ accountId, accountName }: Props) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState<'checking' | 'importing' | null>(null);

  const update = (index: number, row: Row) => {
    setRows((current) => current.map((r, i) => (i === index ? row : r)));
  };

  const check = async (files: File[]) => {
    const fresh = files.map((file) => ({ file, result: null, failed: false }));
    setRows(fresh);
    setBusy('checking');
    await eachFile(fresh, (file) => previewStatements([file]), update);
    setBusy(null);
  };

  const importable = rows.filter((r) => r.result?.status === 'new');

  const runImport = async () => {
    setBusy('importing');
    const indexed = rows.map((row, index) => ({ row, index }));
    for (const { row, index } of indexed.filter(({ row }) => row.result?.status === 'new')) {
      await eachFile(
        [row],
        (file) => importStatements([file]),
        (_, next) => {
          update(index, next);
        },
      );
    }
    setBusy(null);
    await Promise.all(
      [keys.accounts, keys.summary, keys.transactions, keys.statements].map((queryKey) =>
        client.invalidateQueries({ queryKey }),
      ),
    );
  };

  const done = rows.filter((r) => r.result !== null || r.failed).length;

  return (
    <div className="flex flex-col gap-8">
      <section aria-labelledby="import-title" className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <h2 id="import-title" className="text-lg font-semibold">
            {t('import.title')}
          </h2>
          <p className="text-sm text-muted-foreground">{t('import.description')}</p>
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <div className="flex flex-col gap-2">
            <Label htmlFor="statement-files">{t('import.files')}</Label>
            <Input
              id="statement-files"
              type="file"
              accept="application/pdf,.pdf"
              multiple
              disabled={busy !== null}
              className="max-w-sm"
              onChange={(event) => {
                const files = Array.from(event.target.files ?? []);
                event.target.value = '';
                if (files.length > 0) {
                  void check(files);
                }
              }}
            />
          </div>
          <Button
            disabled={busy !== null || importable.length === 0}
            onClick={() => {
              void runImport();
            }}
          >
            {t('import.submit', { count: importable.length })}
          </Button>
          {busy && (
            <p role="status" className="text-sm text-muted-foreground">
              {t(`import.progress.${busy}`, { done, total: rows.length })}
            </p>
          )}
        </div>
        {rows.length > 0 && <Results rows={rows} />}
      </section>
      <StoredStatements accountId={accountId} accountName={accountName} />
    </div>
  );
}

function usePeriod() {
  const format = useFormat();
  return (kind: StatementKind | null, start: string | null) => {
    if (!kind || !start) {
      return '–';
    }
    return kind === 'year' ? start.slice(0, 4) : format.month(start.slice(0, 7));
  };
}

function Outcome({ row }: { row: Row }) {
  const { t } = useTranslation();
  const result = row.result;
  if (row.failed) {
    return <span className="text-destructive">{t('import.failed')}</span>;
  }
  if (!result) {
    return <span className="text-muted-foreground">{t('common.loading')}</span>;
  }
  switch (result.status) {
    case 'rejected':
      return (
        <span className="text-destructive">
          {t('import.rejected', { reason: t(`import.reason.${result.reason ?? 'unreadable'}`) })}
        </span>
      );
    case 'already_imported':
      return <span className="text-muted-foreground">{t('import.alreadyImported')}</span>;
    default:
      return (
        <span>
          {t(result.status === 'imported' ? 'import.imported' : 'import.new', {
            new: result.new_count,
            known: result.known_count,
            fetched: result.matches.length,
          })}
        </span>
      );
  }
}

function Results({ rows }: { rows: Row[] }) {
  const { t } = useTranslation();
  const period = usePeriod();
  const [open, setOpen] = useState<string | null>(null);

  return (
    <Table aria-label={t('import.results')}>
      <TableHeader>
        <TableRow>
          <TableHead>{t('import.file')}</TableHead>
          <TableHead>{t('import.account')}</TableHead>
          <TableHead>{t('import.period')}</TableHead>
          <TableHead className="text-right">{t('import.count')}</TableHead>
          <TableHead>{t('import.balance')}</TableHead>
          <TableHead>{t('import.outcome')}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row, index) => {
          const result = row.result;
          const key = `${String(index)}-${row.file.name}`;
          const matches = result?.matches ?? [];
          return (
            <Fragment key={key}>
              <TableRow data-testid="statement-result">
                <TableCell className="font-medium">{row.file.name}</TableCell>
                <TableCell>{result?.account_name ?? result?.iban ?? '–'}</TableCell>
                <TableCell>{period(result?.kind ?? null, result?.period_start ?? null)}</TableCell>
                <TableCell className="text-right">{result?.transaction_count ?? '–'}</TableCell>
                <TableCell>
                  {result?.balanced === true && (
                    <span className="flex items-center gap-1 text-income">
                      <Check className="size-4" aria-hidden />
                      {t('import.balanced')}
                    </span>
                  )}
                  {result?.balanced === false && (
                    <span className="flex items-center gap-1 text-destructive">
                      <X className="size-4" aria-hidden />
                      {t('import.notBalanced')}
                    </span>
                  )}
                </TableCell>
                <TableCell>
                  <div className="flex flex-wrap items-center gap-2">
                    <Outcome row={row} />
                    {matches.length > 0 && (
                      <Button
                        variant="link"
                        size="sm"
                        className="h-auto p-0"
                        aria-expanded={open === key}
                        onClick={() => {
                          setOpen(open === key ? null : key);
                        }}
                      >
                        {t(open === key ? 'import.hideMatches' : 'import.showMatches')}
                      </Button>
                    )}
                  </div>
                </TableCell>
              </TableRow>
              {open === key && (
                <TableRow>
                  <TableCell colSpan={6} className="bg-muted/40">
                    <Matches matches={matches} />
                  </TableCell>
                </TableRow>
              )}
            </Fragment>
          );
        })}
      </TableBody>
    </Table>
  );
}

function Matches({ matches }: { matches: StatementResult['matches'] }) {
  const { t } = useTranslation();
  const format = useFormat();
  return (
    <Table aria-label={t('import.matches')}>
      <TableHeader>
        <TableRow>
          <TableHead>{t('transactions.date')}</TableHead>
          <TableHead className="text-right">{t('transactions.amount')}</TableHead>
          <TableHead>{t('import.inStatement')}</TableHead>
          <TableHead>{t('import.fetched')}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {matches.map((match, index) => (
          <TableRow key={`${match.booking_date}-${String(index)}`}>
            <TableCell>{format.date(match.booking_date)}</TableCell>
            <TableCell className={amountClass(match.amount)}>
              {format.amount(match.amount)}
            </TableCell>
            <TableCell className="max-w-xs whitespace-normal">
              <span className="font-medium">{match.statement_name}</span>
              <span className="block text-muted-foreground">{match.statement_purpose}</span>
            </TableCell>
            <TableCell className="max-w-xs whitespace-normal">
              <span className="font-medium">{match.fetched_name}</span>
              <span className="block text-muted-foreground">{match.fetched_purpose}</span>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function StoredStatements({ accountId, accountName }: Props) {
  const { t } = useTranslation();
  const format = useFormat();
  const period = usePeriod();
  const statements = useStatements(accountId);
  const list = statements.data ?? [];

  return (
    <section aria-labelledby="stored-title" className="flex flex-col gap-4">
      <h2 id="stored-title" className="text-lg font-semibold">
        {t('import.stored', { account: accountName })}
      </h2>
      {list.some((s) => s.chain_broken) && (
        <Alert>
          <AlertDescription>{t('import.chainBrokenHint')}</AlertDescription>
        </Alert>
      )}
      {statements.isPending ? (
        <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
      ) : list.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('import.noneStored')}</p>
      ) : (
        <Table aria-label={t('import.stored', { account: accountName })}>
          <TableHeader>
            <TableRow>
              <TableHead>{t('import.period')}</TableHead>
              <TableHead className="text-right">{t('import.number')}</TableHead>
              <TableHead className="text-right">{t('import.count')}</TableHead>
              <TableHead className="text-right">{t('import.opening')}</TableHead>
              <TableHead className="text-right">{t('import.closing')}</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {list.map((statement) => (
              <TableRow key={statement.id} data-testid="stored-statement">
                <TableCell>{period(statement.kind, statement.period_start)}</TableCell>
                <TableCell className="text-right">{statement.number}</TableCell>
                <TableCell className="text-right">{statement.transaction_count}</TableCell>
                <TableCell className="text-right">
                  {format.amount(statement.opening_balance)}
                </TableCell>
                <TableCell className="text-right">
                  {format.amount(statement.closing_balance)}
                </TableCell>
                <TableCell>
                  {statement.chain_broken && (
                    <Badge variant="destructive">{t('import.chainBroken')}</Badge>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  );
}
