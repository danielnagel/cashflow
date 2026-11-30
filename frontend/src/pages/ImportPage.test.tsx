import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { StatementResult, StoredStatement } from '@/lib/api';
import { mockApi, renderWithProviders, respond, type ApiMock } from '@/test-utils';
import { ImportPage } from './ImportPage';

function result(overrides: Partial<StatementResult> = {}): StatementResult {
  return {
    file_name: 'may.pdf',
    status: 'new',
    reason: null,
    account_id: 'checking',
    account_name: 'Girokonto',
    iban: 'DE94123456780000001234',
    kind: 'month',
    number: 5,
    period_start: '2026-05-01',
    period_end: '2026-05-31',
    opening_balance: '100.00',
    closing_balance: '200.00',
    balanced: true,
    transaction_count: 30,
    new_count: 28,
    known_count: 0,
    matches: [
      {
        booking_date: '2026-05-29',
        amount: '-3.50',
        statement_name: 'VISA BAECKEREI KORN',
        statement_purpose: 'NR XXXX 4321',
        fetched_name: 'BAECKEREI KORN',
        fetched_purpose: 'NR XXXX 4321 BEISPIELSTADT DE KAUFUMSATZ',
      },
      {
        booking_date: '2026-05-30',
        amount: '-84.00',
        statement_name: 'Stadtwerke Beispielstadt',
        statement_purpose: 'Abschlag',
        fetched_name: 'Stadtwerke Beispielstadt',
        fetched_purpose: 'Abschlag Strom',
      },
    ],
    ...overrides,
  };
}

const PREVIEWS: Record<string, StatementResult> = {
  'may.pdf': result(),
  'june.pdf': result({
    file_name: 'june.pdf',
    status: 'rejected',
    reason: 'not_balanced',
    period_start: '2026-06-01',
    balanced: false,
    new_count: 0,
    matches: [],
  }),
  'savings.pdf': result({
    file_name: 'savings.pdf',
    account_name: 'Tagesgeld',
    kind: 'year',
    period_start: '2025-01-01',
    status: 'already_imported',
    new_count: 0,
    matches: [],
  }),
};

const STORED: StoredStatement[] = [
  {
    id: 's4',
    kind: 'month',
    number: 4,
    period_start: '2026-04-01',
    period_end: '2026-04-30',
    opening_balance: '50.00',
    closing_balance: '90.00',
    transaction_count: 12,
    imported_at: '2026-11-20T10:00:00Z',
    chain_broken: false,
  },
  {
    id: 's5',
    kind: 'month',
    number: 5,
    period_start: '2026-05-01',
    period_end: '2026-05-31',
    opening_balance: '100.00',
    closing_balance: '200.00',
    transaction_count: 30,
    imported_at: '2026-11-20T10:00:00Z',
    chain_broken: true,
  },
];

function fileName(init: RequestInit | undefined): string {
  const file = (init?.body as FormData).get('files') as File;
  return file.name;
}

function pdf(name: string) {
  return new File(['%PDF-1.4'], name, { type: 'application/pdf' });
}

function setUp(stored: StoredStatement[] = []) {
  const imported: string[] = [];
  const fetch = mockApi({
    '/api/statements/preview': respond((init) => [PREVIEWS[fileName(init)]]),
    '/api/statements': respond((init) => {
      if (init?.method !== 'POST') {
        return imported.length > 0 ? STORED : stored;
      }
      const name = fileName(init);
      imported.push(name);
      return [{ ...PREVIEWS[name], status: 'imported' }];
    }),
  });
  renderWithProviders(<ImportPage accountId="checking" accountName="Girokonto" />);
  return { fetch, imported };
}

function uploads(fetch: ApiMock, path: string) {
  return fetch.mock.calls.filter(([input, init]) => input === path && init?.method === 'POST')
    .length;
}

function rowOf(name: string) {
  const row = screen
    .getAllByTestId('statement-result')
    .find((r) => within(r).queryByText(name) !== null);
  if (!row) {
    throw new Error(`No row for ${name}`);
  }
  return row;
}

describe('ImportPage', () => {
  it('checks every chosen file on its own and shows one row per statement', async () => {
    const { fetch } = setUp();

    await userEvent.upload(screen.getByLabelText('Account statements (PDF)'), [
      pdf('may.pdf'),
      pdf('june.pdf'),
      pdf('savings.pdf'),
    ]);

    await waitFor(() => {
      expect(rowOf('may.pdf')).toHaveTextContent(
        'Ready: 28 new, 2 already fetched, 0 already imported',
      );
    });
    expect(uploads(fetch, '/api/statements/preview')).toBe(3);
    expect(rowOf('may.pdf')).toHaveTextContent('May 2026');
    expect(rowOf('may.pdf')).toHaveTextContent('balances');
    expect(rowOf('june.pdf')).toHaveTextContent('does not balance');
    expect(rowOf('june.pdf')).toHaveTextContent(
      'Rejected: opening balance and transactions do not add up to the closing balance',
    );
    expect(rowOf('savings.pdf')).toHaveTextContent('Tagesgeld');
    expect(rowOf('savings.pdf')).toHaveTextContent('2025');
    expect(rowOf('savings.pdf')).toHaveTextContent('Already imported');
    expect(screen.getByRole('button', { name: 'Import 1 statement' })).toBeEnabled();
    expect(uploads(fetch, '/api/statements')).toBe(0);
  });

  it('compares statement and fetched texts of the tolerance matches', async () => {
    setUp();
    await userEvent.upload(screen.getByLabelText('Account statements (PDF)'), pdf('may.pdf'));

    await userEvent.click(await screen.findByRole('button', { name: 'Compare already fetched' }));

    const matches = screen.getByRole('table', { name: 'Transactions already fetched' });
    expect(within(matches).getAllByRole('row')).toHaveLength(3);
    expect(matches).toHaveTextContent('VISA BAECKEREI KORN');
    expect(matches).toHaveTextContent('NR XXXX 4321 BEISPIELSTADT DE KAUFUMSATZ');
  });

  it('imports only the statements that passed and lists the stored ones', async () => {
    const { fetch, imported } = setUp();
    expect(await screen.findByText('No statements imported yet.')).toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText('Account statements (PDF)'), [
      pdf('may.pdf'),
      pdf('june.pdf'),
    ]);

    await userEvent.click(await screen.findByRole('button', { name: 'Import 1 statement' }));

    await waitFor(() => {
      expect(rowOf('may.pdf')).toHaveTextContent('Imported: 28 new');
    });
    expect(imported).toEqual(['may.pdf']);
    expect(uploads(fetch, '/api/statements')).toBe(1);
    const stored = await screen.findAllByTestId('stored-statement');
    expect(stored).toHaveLength(2);
    expect(stored[1]).toHaveTextContent('Balance chain broken');
    expect(stored[0]).not.toHaveTextContent('Balance chain broken');
    expect(screen.getByRole('button', { name: 'Import 0 statements' })).toBeDisabled();
  });
});
