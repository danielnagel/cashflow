import { expect, test, type Page } from '@playwright/test';
import { euros, fetchNow, reset, setBank, setUpOn } from './helpers';

const DAY = '2026-11-20';
const RENT = 'Hausverwaltung Beispiel';

test.beforeEach(async ({ request, page }) => {
  await reset(request);
  await setUpOn(page, request, DAY);
});

function nav(page: Page, name: string | RegExp) {
  return page
    .getByRole('navigation', { name: 'Pages' })
    .getByRole('link', typeof name === 'string' ? { name, exact: true } : { name });
}

function group(page: Page, name: string) {
  return page.getByRole('listitem', { name, exact: true });
}

async function acceptAll(page: Page) {
  await nav(page, /^Review/).click();
  await page.getByRole('button', { name: 'Accept all suggestions' }).click();
  await expect(page.getByRole('button', { name: 'Accept all suggestions' })).toBeDisabled();
}

async function searchTransactions(page: Page, text: string) {
  await nav(page, 'Transactions').click();
  await page.getByLabel('Search name or purpose').fill(text);
  const rows = page.getByTestId('transaction-row');
  await expect(rows.filter({ hasNotText: text })).toHaveCount(0);
  await expect(rows.first()).toContainText(text);
  return rows;
}

test('after the fetch the review suggests fixed and variable', async ({ page }) => {
  const dot = page.getByTestId('review-count');
  await expect(dot).toBeVisible();
  const count = await dot.textContent();

  await nav(page, /^Review/).click();

  await expect(
    page.getByRole('heading', { name: `${count} transactions to review` }),
  ).toBeVisible();
  for (const name of [RENT, 'Muster Software GmbH', 'Streamingdienst Europe B.V.']) {
    await expect(group(page, name).getByTestId('suggestion')).toHaveText(/^Suggestion: fixed/);
  }
  for (const name of ['REWE MARKT GMBH', 'ARAL STATION']) {
    await expect(group(page, name).getByTestId('suggestion')).toHaveText(/^Suggestion: variable/);
  }
});

test('accepting, changing and leaving uncategorized empties the review', async ({ page }) => {
  await nav(page, /^Review/).click();
  await group(page, RENT).getByRole('button', { name: 'Accept' }).click();
  await expect(group(page, RENT)).toHaveCount(0);
  await group(page, 'ARAL STATION').getByRole('button', { name: 'Fixed' }).click();
  await expect(group(page, 'ARAL STATION')).toHaveCount(0);

  await page.getByRole('button', { name: 'Accept all suggestions' }).click();
  await expect(page.getByTestId('suggestion').filter({ hasText: /^Suggestion/ })).toHaveCount(0);
  await page.getByRole('checkbox', { name: 'Select all' }).check();
  await page
    .getByRole('toolbar', { name: 'Selected counterparties' })
    .getByRole('button', { name: 'Leave uncategorized' })
    .click();

  await expect(page.getByText('Everything is reviewed.')).toBeVisible();
  await expect(page.getByTestId('review-count')).toHaveCount(0);
  const aral = await searchTransactions(page, 'ARAL STATION');
  await expect(aral.first()).toContainText('fixed');
});

test('a new month is decided by the rule without review', async ({ page, request }) => {
  await acceptAll(page);

  await setBank(request, { days_ahead: 12 });
  await fetchNow(page);

  const rent = await searchTransactions(page, RENT);
  await expect(rent.first()).toContainText('Dec 1, 2026');
  await expect(rent.first().getByRole('button', { name: /^Change fixed\/variable/ })).toHaveText(
    'fixed',
  );
  await nav(page, /^Review/).click();
  await expect(page.getByRole('heading', { name: /to review$/ })).toBeVisible();
  await expect(group(page, RENT)).toHaveCount(0);
});

test('a single transaction changed by hand stays so after the next fetch', async ({
  page,
  request,
}) => {
  await acceptAll(page);
  const rent = await searchTransactions(page, RENT);
  const october = rent.filter({ hasText: 'Oct 1, 2026' });

  await october.getByRole('button', { name: /^Change fixed\/variable/ }).click();
  await expect(page.getByText(/A rule decides this counterparty/)).toBeVisible();
  await page.getByRole('button', { name: 'Only this transaction' }).click();
  await expect(october.getByRole('button', { name: /^Change fixed\/variable/ })).toHaveText(
    'variable',
  );

  await setBank(request, { days_ahead: 12 });
  await fetchNow(page);

  await expect(rent.first()).toContainText('Dec 1, 2026');
  await expect(rent.first().getByRole('button', { name: /^Change fixed\/variable/ })).toHaveText(
    'fixed',
  );
  await expect(october.getByRole('button', { name: /^Change fixed\/variable/ })).toHaveText(
    'variable',
  );
});

test('after deleting its rule the next transaction is reviewed again', async ({
  page,
  request,
}) => {
  await acceptAll(page);
  await nav(page, 'Rules').click();
  await page
    .getByTestId('rule-row')
    .filter({ hasText: RENT })
    .getByRole('button', { name: 'Delete' })
    .click();
  await expect(page.getByTestId('rule-row').filter({ hasText: RENT })).toHaveCount(0);

  await setBank(request, { days_ahead: 12 });
  await fetchNow(page);
  await nav(page, /^Review/).click();

  await expect(group(page, RENT)).toContainText('1 transaction');
  await expect(page.getByTestId('review-count')).toBeVisible();
});

test('the current month shows the standing order still expected', async ({ page, request }) => {
  await acceptAll(page);
  await nav(page, 'Overview').click();
  const expenses = page.getByRole('button', { name: /^Expenses November 2026: / });
  const before = await expenses.getAttribute('aria-label');

  await page.getByRole('button', { name: /^Expected expenses November 2026: / }).click();
  const expected = page.getByRole('region', { name: 'Expected expenses November 2026' });
  await expect(expected.getByRole('row', { name: /Kita Sonnenschein e\.V\./ })).toContainText(
    'as last month',
  );

  await setBank(request, { days_ahead: 10 });
  await fetchNow(page);

  await expect(expenses).not.toHaveAttribute('aria-label', before ?? '');
  const amount = (label: string | null) => euros((label ?? '').split(': ')[1] ?? '');
  expect(amount(await expenses.getAttribute('aria-label'))).toBeGreaterThan(amount(before) + 179);
  // The bank booked everything up to the end of the month: nothing is expected any more.
  await expect(
    page.getByRole('button', { name: /^Expected expenses November 2026: / }),
  ).toHaveCount(0);
});
