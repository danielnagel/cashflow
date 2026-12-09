import { expect, test, type Page } from '@playwright/test';
import { accountButton, addBooking, euros, fetchNow, reset, setUpOn } from './helpers';

const DAY = '2026-11-03';

test.beforeEach(async ({ request, page }) => {
  await reset(request);
  await setUpOn(page, request, DAY);
  await page.getByRole('link', { name: /^Review/ }).click();
  await page.getByRole('button', { name: 'Accept all suggestions' }).click();
  await expect(page.getByRole('button', { name: 'Accept all suggestions' })).toBeDisabled();
  await page.getByRole('link', { name: 'Allowance' }).click();
});

async function remaining(page: Page) {
  return euros(await page.getByTestId('allowance-remaining').locator('span').nth(1).textContent());
}

test('variable spending lowers the allowance, a planned fixed one does not', async ({
  page,
  request,
}) => {
  await expect(page.getByText(/Choose what starts a budget month/)).toBeVisible();
  await page.getByLabel('Budget month starts with').selectOption('salary');
  await expect(page.getByTestId('budget-month')).toHaveText(
    /^Budget month Oct \d+, 2026 – Nov \d+, 2026 \(expected\)$/,
  );
  const before = await remaining(page);
  const expected = page.getByRole('region', { name: 'Still expected this budget month' });
  await expect(expected.getByRole('row', { name: /Mobilfunk Muster GmbH/ })).toBeVisible();

  await addBooking(request, { booking_date: DAY, amount: '-50.00', name: 'Moebelhaus' });
  await fetchNow(page);
  await expect.poll(() => remaining(page)).toBeCloseTo(before - 50, 2);

  await addBooking(request, { booking_date: DAY, amount: '-19.99', name: 'Mobilfunk Muster GmbH' });
  await fetchNow(page);
  await expect(expected.getByRole('row', { name: /Mobilfunk Muster GmbH/ })).toHaveCount(0);
  expect(await remaining(page)).toBeCloseTo(before - 50, 2);
});

test('a deposit before the first starts the budget month of the household account', async ({
  page,
}) => {
  await accountButton(page, 'Tagesgeld').click();
  await expect(accountButton(page, 'Tagesgeld')).toHaveAttribute('aria-pressed', 'true');
  await page.getByLabel('Budget month starts with').selectOption('deposit');

  // 1 November 2026 is a Sunday: the standing order came on Friday 30 October.
  const month = page.getByTestId('budget-month');
  await expect(month).toHaveText('Budget month Oct 30, 2026 – Nov 30, 2026 (expected)');
  await page.getByRole('button', { name: 'Previous budget month' }).click();
  await expect(month).toHaveText('Budget month Oct 1, 2026 – Oct 29, 2026');
  // The balance at the start of the budget month is carried over.
  const hint = page.getByTestId('allowance-available');
  await expect(hint).toContainText(/carried over €[\d,.]+ \+ fixed income €200\.00/);
  const carried = euros(
    /carried over (€[\d,.]+)/.exec((await hint.textContent()) ?? '')?.[1] ?? null,
  );
  await expect.poll(() => remaining(page)).toBeCloseTo(carried + 200, 2);
});

test('the balance shows what is left once the pending transactions are booked', async ({
  page,
}) => {
  await expect(page.getByTestId('balance')).toHaveText(
    /^Balance €[\d,.]+ on Nov 3, 2026 after pending \(€[\d,.]+ booked, -€[\d,.]+ pending\)$/,
  );
  const text = (await page.getByTestId('balance').textContent()) ?? '';
  const [available, booked, pending] = [...text.matchAll(/-?€[\d,.]+/g)].map((m) => euros(m[0]));
  expect(available).toBeCloseTo((booked ?? 0) + (pending ?? 0), 2);
});
