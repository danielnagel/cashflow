import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { Transaction } from '@/lib/api';
import { FixvarDialog } from './FixvarDialog';

function transaction(overrides: Partial<Transaction> = {}): Transaction {
  return {
    id: 't1',
    booking_date: '2026-11-01',
    value_date: '2026-11-01',
    amount: '-950.00',
    currency: 'EUR',
    counterparty_name: 'Hausverwaltung Beispiel',
    counterparty_iban: null,
    purpose: 'Miete',
    posting_text: 'Dauerauftrag',
    card_payment: false,
    balance_after: null,
    fixvar: 'fixed',
    fixvar_status: 'confirmed',
    fixvar_confidence: null,
    rule_id: 'rule-1',
    manual_override: false,
    ...overrides,
  };
}

describe('FixvarDialog', () => {
  it('asks whether to change the rule for future or also past transactions', async () => {
    const onChange = vi.fn();
    render(
      <FixvarDialog
        transaction={transaction()}
        pending={false}
        onChange={onChange}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText(/A rule decides this counterparty/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'variable' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Change the rule: also past transactions' }),
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Change the rule: future transactions only' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Only this transaction' }));

    expect(onChange.mock.calls).toEqual([
      ['variable', 'all'],
      ['variable', 'future'],
      ['variable', 'single'],
    ]);
  });

  it('offers a new rule when the counterparty has none', async () => {
    const onChange = vi.fn();
    render(
      <FixvarDialog
        transaction={transaction({ rule_id: null, fixvar: null, fixvar_status: 'uncategorized' })}
        pending={false}
        onChange={onChange}
        onClose={vi.fn()}
      />,
    );

    await userEvent.click(screen.getByRole('button', { name: 'variable' }));
    await userEvent.click(
      screen.getByRole('button', { name: 'Rule for this counterparty: future transactions' }),
    );

    expect(onChange).toHaveBeenCalledWith('variable', 'future');
  });
});
