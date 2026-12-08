import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { MonthSummary } from '@/lib/api';
import { renderWithProviders } from '@/test-utils';
import { MonthlyChart } from './MonthlyChart';

const DATA: MonthSummary[] = [
  { month: '2026-10', income: '3000', expense: '2500', diff: '500', complete: true },
  {
    month: '2026-11',
    income: '1000',
    expense: '688',
    diff: '312',
    complete: false,
    pending_income: '0',
    pending_expense: '225',
    forecast: '87',
    pending_items: [],
  },
];

// Recharts measures its container; give it a size in jsdom.
vi.mock('recharts', async (importOriginal) => {
  const original = await importOriginal<typeof import('recharts')>();
  return {
    ...original,
    ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
      <div style={{ width: 800, height: 320 }}>
        <original.ResponsiveContainer width={800} height={320}>
          {children}
        </original.ResponsiveContainer>
      </div>
    ),
  };
});

describe('MonthlyChart', () => {
  it('shows the forecast of the current month next to its difference', () => {
    renderWithProviders(<MonthlyChart data={DATA} selected={null} onSelect={vi.fn()} />);

    expect(screen.getByText('+€312 → +€87')).toBeInTheDocument();
    expect(screen.getByText('+€500')).toBeInTheDocument();
  });

  it('makes the expected segment its own button', async () => {
    const onSelect = vi.fn();
    renderWithProviders(<MonthlyChart data={DATA} selected={null} onSelect={onSelect} />);

    await userEvent.click(
      screen.getByRole('button', { name: 'Expected expenses November 2026: €225.00' }),
    );

    expect(onSelect).toHaveBeenCalledWith({ month: '2026-11', kind: 'expense', pending: true });
    expect(screen.queryByRole('button', { name: /^Expected income/ })).toBeNull();
  });
});
