import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { FixedCosts } from '@/lib/api';
import { mockApi, renderWithProviders } from '@/test-utils';
import { FixedCostsPage } from './FixedCostsPage';

function cost(name: string, amount: string, interval: number, monthly: string) {
  return {
    rule_id: name,
    counterparty_name: name,
    amount,
    interval,
    monthly,
    last_booking: '2026-11-01',
    next_due: '2026-12-01',
  };
}

const COSTS: FixedCosts = {
  income: '3245.67',
  expense: '982.45',
  difference: '2263.22',
  items: [
    cost('Muster Software GmbH', '3245.67', 1, '3245.67'),
    cost('Hausverwaltung Beispiel', '-950.00', 1, '-950.00'),
    cost('Muster Versicherung AG', '-389.40', 12, '-32.45'),
  ],
};

describe('FixedCostsPage', () => {
  it('sets fixed income against fixed expenses per month', async () => {
    mockApi({ '/api/fixed-costs': COSTS });
    renderWithProviders(<FixedCostsPage accountId="checking" />);

    expect(await screen.findByTestId('fixed-difference')).toHaveTextContent('€2,263.22');
    expect(screen.getByTestId('fixed-income')).toHaveTextContent('€3,245.67');
    expect(screen.getByTestId('fixed-expense')).toHaveTextContent('€982.45');

    const income = screen.getByRole('region', { name: 'Fixed income' });
    expect(within(income).getAllByRole('row')).toHaveLength(2);
    const expenses = screen.getByRole('region', { name: 'Fixed expenses' });
    const insurance = within(expenses).getByRole('row', { name: /Muster Versicherung AG/ });
    expect(insurance).toHaveTextContent('-€389.40');
    expect(insurance).toHaveTextContent('every 12 months');
    expect(insurance).toHaveTextContent('-€32.45');
  });

  it('points to the review without fixed costs', async () => {
    mockApi({
      '/api/fixed-costs': { income: '0', expense: '0', difference: '0', items: [] },
    });
    renderWithProviders(<FixedCostsPage accountId="checking" />);

    expect(await screen.findByText(/Decide them on the Review page/)).toBeVisible();
    expect(screen.queryByRole('region')).toBeNull();
  });
});
