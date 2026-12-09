import { expect, test } from '@playwright/test';
import { euros, reset, setUpOn } from './helpers';

test.beforeEach(async ({ request, page }) => {
  await reset(request);
  await setUpOn(page, request, '2026-11-20');
});

test('the fixed costs set fixed income against fixed expenses', async ({ page }) => {
  const nav = page.getByRole('navigation', { name: 'Pages' });
  await nav.getByRole('link', { name: 'Fixed costs' }).click();
  await expect(page.getByText(/Decide them on the Review page/)).toBeVisible();

  await nav.getByRole('link', { name: /^Review/ }).click();
  await page.getByRole('button', { name: 'Accept all suggestions' }).click();
  await expect(page.getByRole('button', { name: 'Accept all suggestions' })).toBeDisabled();
  await nav.getByRole('link', { name: 'Fixed costs' }).click();

  const income = page.getByRole('region', { name: 'Fixed income' });
  await expect(income.getByRole('row', { name: /Muster Software GmbH/ })).toContainText(
    '€3,245.67',
  );
  const expenses = page.getByRole('region', { name: 'Fixed expenses' });
  await expect(expenses.getByRole('row', { name: /Hausverwaltung Beispiel/ })).toContainText(
    '-€950.00',
  );
  await expect(expenses.getByRole('row', { name: /REWE/ })).toHaveCount(0);

  const value = async (id: string) =>
    euros(await page.getByTestId(id).locator('span').nth(1).textContent());
  const fixedIncome = await value('fixed-income');
  const fixedExpense = await value('fixed-expense');
  expect(fixedIncome).toBe(3245.67);
  expect(await value('fixed-difference')).toBeCloseTo(fixedIncome - fixedExpense, 2);
});
