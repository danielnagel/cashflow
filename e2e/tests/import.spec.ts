import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { accountButton, monthName, reset, setUp } from './helpers';

const CHECKING = 'DE94123456780000001234';
const SAVINGS = 'DE95123456780000005678';
const DAY = 24 * 60 * 60 * 1000;

type Upload = { name: string; mimeType: string; buffer: Buffer };

/** The first day the fake bank delivers on the first fetch: 90 days including today. */
const fetchStart = new Date(Date.now() - 89 * DAY);

/** Month key `offset` months away from the month of the first fetched day. */
function fromFetchStart(offset: number): string {
  const date = new Date(fetchStart.getFullYear(), fetchStart.getMonth() + offset, 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`;
}

/** Offset of a month key relative to the current month, as used by the chart helpers. */
function offsetOf(month: string): number {
  const [year = 0, number = 1] = month.split('-').map(Number);
  const now = new Date();
  return (year - now.getFullYear()) * 12 + (number - 1 - now.getMonth());
}

function day(value: Date): string {
  return new Intl.DateTimeFormat('en', { dateStyle: 'medium' }).format(value);
}

async function statement(
  request: APIRequestContext,
  period: string,
  options: { iban?: string; unbalanced?: boolean; foreign?: boolean } = {},
): Promise<Upload> {
  const params = new URLSearchParams({
    iban: options.iban ?? CHECKING,
    period,
    unbalanced: String(options.unbalanced ?? false),
    foreign: String(options.foreign ?? false),
  });
  const response = await request.get(`/api/_test/statement?${params.toString()}`);
  expect(response.status()).toBe(200);
  return { name: `${period}.pdf`, mimeType: 'application/pdf', buffer: await response.body() };
}

async function choose(page: Page, files: Upload[]) {
  await page.getByLabel('Account statements (PDF)').setInputFiles(files);
  await expect(page.getByRole('status').filter({ hasText: 'Checking' })).toHaveCount(0);
}

function result(page: Page, file: string) {
  return page.getByTestId('statement-result').filter({ hasText: file });
}

async function importAll(page: Page, count: number) {
  const label = count === 1 ? 'Import 1 statement' : `Import ${String(count)} statements`;
  await page.getByRole('button', { name: label }).click();
  await expect(page.getByRole('button', { name: 'Import 0 statements' })).toBeDisabled();
}

/** Booked transactions of the selected account in a month, straight from the API. */
async function transactionsIn(page: Page, month: string) {
  const accounts = (await (await page.request.get('/api/accounts')).json()) as {
    selected_id: string;
  };
  const response = await page.request.get(
    `/api/transactions?account_id=${accounts.selected_id}&month=${month}&page_size=200`,
  );
  return ((await response.json()) as { items: { counterparty_name: string }[] }).items;
}

test.beforeEach(async ({ request, page }) => {
  await reset(request);
  await setUp(page);
  await page.getByRole('link', { name: 'Import' }).click();
});

test('a statement is previewed, imported and shows up in the chart', async ({ page, request }) => {
  const month = fromFetchStart(-2);
  const file = await statement(request, month);
  await expect(page.getByText('No statements imported yet.')).toBeVisible();

  await choose(page, [file]);

  await expect(result(page, file.name)).toContainText('balances');
  await expect(result(page, file.name)).toContainText(/Ready: \d+ new, 0 already fetched/);

  await importAll(page, 1);

  await expect(result(page, file.name)).toContainText(/Imported: \d+ new/);
  await expect(page.getByTestId('stored-statement')).toHaveCount(1);

  await page.getByRole('link', { name: 'Overview' }).click();
  const offset = offsetOf(month);
  for (let shown = -3; shown > offset; shown--) {
    await page.getByRole('button', { name: 'Previous month' }).click();
  }
  await expect(page.getByTestId('chart-range')).toContainText(monthName(offset));
  await expect(
    page.getByRole('button', { name: `Income ${monthName(offset)}: €3,245.67` }),
  ).toBeVisible();
});

test('importing again or overlapping the fetch adds no duplicates', async ({ page, request }) => {
  // Completely within the days the first fetch delivered.
  const month = fromFetchStart(1);
  const overlap = await statement(request, month);
  const fetched = await transactionsIn(page, month);

  await choose(page, [overlap]);
  await expect(result(page, overlap.name)).toContainText(
    `Ready: 0 new, ${String(fetched.length)} already fetched, 0 already imported`,
  );
  await result(page, overlap.name).getByRole('button', { name: 'Compare already fetched' }).click();
  await expect(page.getByRole('table', { name: 'Transactions already fetched' })).toContainText(
    'VISA BAECKEREI KORN',
  );
  await importAll(page, 1);
  await expect(result(page, overlap.name)).toContainText('Imported: 0 new');
  expect(await transactionsIn(page, month)).toHaveLength(fetched.length);

  await choose(page, [overlap]);
  await expect(result(page, overlap.name)).toContainText('Already imported');
  await expect(page.getByRole('button', { name: 'Import 0 statements' })).toBeDisabled();
  expect(await transactionsIn(page, month)).toHaveLength(fetched.length);
});

test('broken statements are named and the others imported, a missing one is a gap', async ({
  page,
  request,
}) => {
  const older = await statement(request, fromFetchStart(-3));
  const newer = await statement(request, fromFetchStart(-1));
  const broken = await statement(request, fromFetchStart(-2), { unbalanced: true });
  const foreign = {
    ...(await statement(request, fromFetchStart(-4), { foreign: true })),
    name: 'foreign.pdf',
  };
  const notPdf = { name: 'notes.pdf', mimeType: 'application/pdf', buffer: Buffer.from('notes') };

  await choose(page, [older, broken, newer, foreign, notPdf]);

  await expect(result(page, broken.name)).toContainText('does not balance');
  await expect(result(page, broken.name)).toContainText(
    'Rejected: opening balance and transactions do not add up',
  );
  await expect(result(page, foreign.name)).toContainText(
    'Rejected: the account is not known from the bank',
  );
  await expect(result(page, notPdf.name)).toContainText('Rejected: not a readable PDF');
  await importAll(page, 2);
  await expect(page.getByTestId('stored-statement')).toHaveCount(2);

  const [year = 0, month = 1] = fromFetchStart(-2).split('-').map(Number);
  const missingFrom = day(new Date(year, month - 1, 1));
  const missingTo = day(new Date(year, month, 0));
  const gap = page.getByTestId('gap-warning').filter({ hasText: missingFrom });
  await expect(gap).toContainText(`Transactions from ${missingFrom} to ${missingTo} are missing.`);

  await page.getByRole('link', { name: 'Overview' }).click();
  await gap.getByRole('link', { name: 'Import the account statement' }).click();
  await expect(page.getByRole('heading', { name: 'Import account statements' })).toBeVisible();
});

test('a statement of the other account is imported there', async ({ page, request }) => {
  const lastYear = String(new Date().getFullYear() - 1);
  const savings = await statement(request, lastYear, { iban: SAVINGS });

  await choose(page, [savings]);
  await expect(result(page, savings.name)).toContainText('Tagesgeld');
  await importAll(page, 1);

  await expect(page.getByText('No statements imported yet.')).toBeVisible();
  await accountButton(page, 'Tagesgeld').click();
  await expect(
    page.getByRole('heading', { name: 'Imported statements of Tagesgeld' }),
  ).toBeVisible();
  await expect(page.getByTestId('stored-statement')).toHaveCount(1);
  await expect(page.getByTestId('stored-statement')).toContainText(lastYear);
});
