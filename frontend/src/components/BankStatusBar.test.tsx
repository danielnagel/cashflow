import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import type { Account } from '@/lib/api';
import { BankStatusBar } from './BankStatusBar';

const account: Account = {
  id: 'a1',
  iban: 'DE02120300000000202051',
  name: 'Checking',
  product_name: 'Checking',
  owner_name: 'Test',
  covered_from: '2026-09-01',
  covered_to: '2026-12-08',
  fetch: { state: 'done', error: null },
  last_run: null,
  gaps: [],
  balance: { amount: '285.84', date: '2026-12-08', pending: '0', available: '285.84' },
  budget_anchor: 'none',
  review_count: 0,
};

function renderBar(balance: Account['balance']) {
  render(
    <MemoryRouter>
      <BankStatusBar
        status={{ state: 'unlocked', fetching: false, error: null }}
        account={{ ...account, balance }}
        busy={false}
        onFetch={() => {}}
        onLock={() => {}}
        onUnlock={() => {}}
      />
    </MemoryRouter>,
  );
}

describe('BankStatusBar', () => {
  it('shows the balance less what is pending', () => {
    renderBar({ amount: '285.84', date: '2026-12-08', pending: '-135.73', available: '150.11' });

    expect(screen.getByTestId('balance')).toHaveTextContent(
      /^Balance €150\.11 on Dec 8, 2026 after pending \(€285\.84 booked, -€135\.73 pending\)$/,
    );
  });

  it('shows the booked balance alone without pending', () => {
    renderBar(account.balance);

    expect(screen.getByTestId('balance')).toHaveTextContent(/^Balance €285\.84 on Dec 8, 2026$/);
  });
});
