import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { Review, ReviewGroup } from '@/lib/api';
import { mockApi, renderWithProviders, respond } from '@/test-utils';
import { ReviewPage } from './ReviewPage';

function group(key: string, name: string, suggestion: ReviewGroup['suggestion'], count = 1) {
  return {
    key,
    direction: 'out',
    counterparty_name: name,
    suggestion,
    confidence: suggestion === 'fixed' ? 'high' : null,
    count,
    items: [
      {
        id: `${key}-1`,
        booking_date: '2026-11-01',
        amount: '-950.00',
        counterparty_name: name,
        purpose: 'Miete',
        fixvar: suggestion,
        fixvar_status: suggestion ? 'suggested' : 'uncategorized',
        fixvar_confidence: null,
      },
    ],
  } satisfies ReviewGroup;
}

const REVIEW: Review = {
  count: 5,
  groups: [
    group('iban:rent', 'Hausverwaltung Beispiel', 'fixed', 3),
    group('name:REWE', 'REWE MARKT GMBH', 'variable'),
    group('name:ONE', 'Flohmarkt', null),
  ],
};

function render() {
  const decisions: unknown[] = [];
  const fetch = mockApi({
    '/api/review': REVIEW,
    '/api/review/decide': respond((init) => {
      decisions.push(JSON.parse(init?.body as string));
      return { decided: 1 };
    }),
  });
  renderWithProviders(<ReviewPage accountId="checking" />);
  return { fetch, decisions };
}

describe('ReviewPage', () => {
  it('lists one group per counterparty with its suggestion', async () => {
    render();

    const rent = await screen.findByRole('listitem', { name: 'Hausverwaltung Beispiel' });
    expect(rent).toHaveTextContent('outgoing · 3 transactions');
    expect(rent).toHaveTextContent('Suggestion: fixed (high confidence)');
    const single = screen.getByRole('listitem', { name: 'Flohmarkt' });
    expect(single).toHaveTextContent('No suggestion');
    expect(within(single).getByRole('button', { name: 'Accept' })).toBeDisabled();
    expect(screen.getByRole('heading', { name: '5 transactions to review' })).toBeVisible();
  });

  it('accepts all suggestions at once', async () => {
    const { decisions } = render();

    await userEvent.click(await screen.findByRole('button', { name: 'Accept all suggestions' }));

    await waitFor(() => {
      expect(decisions).toEqual([
        { account_id: 'checking', keys: ['iban:rent', 'name:REWE'], decision: 'accept' },
      ]);
    });
  });

  it('decides the selected groups together', async () => {
    const { decisions } = render();
    const toolbar = await screen.findByRole('toolbar', { name: 'Selected counterparties' });
    expect(within(toolbar).getByRole('button', { name: 'Fixed' })).toBeDisabled();

    await userEvent.click(screen.getByRole('checkbox', { name: 'Select REWE MARKT GMBH' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select Flohmarkt' }));
    expect(toolbar).toHaveTextContent('2 selected');
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Leave uncategorized' }));

    await waitFor(() => {
      expect(decisions).toEqual([
        { account_id: 'checking', keys: ['name:REWE', 'name:ONE'], decision: 'none' },
      ]);
    });
  });

  it('decides a single group against its suggestion', async () => {
    const { decisions } = render();
    const rent = await screen.findByRole('listitem', { name: 'Hausverwaltung Beispiel' });

    await userEvent.click(within(rent).getByRole('button', { name: 'Variable' }));

    await waitFor(() => {
      expect(decisions).toEqual([
        { account_id: 'checking', keys: ['iban:rent'], decision: 'variable' },
      ]);
    });
  });

  it('shows the transactions of a group on request', async () => {
    render();
    const rent = await screen.findByRole('listitem', { name: 'Hausverwaltung Beispiel' });
    expect(within(rent).queryByText('Miete')).toBeNull();

    await userEvent.click(within(rent).getByRole('button', { name: 'Hausverwaltung Beispiel' }));

    expect(within(rent).getByText('Miete')).toBeVisible();
    expect(within(rent).getByText('fixed?')).toBeVisible();
  });
});
