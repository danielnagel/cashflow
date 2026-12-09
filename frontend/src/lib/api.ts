export type Health = {
  status: 'ok' | 'unavailable';
  database: 'ok' | 'unreachable';
};

export type ErrorCode =
  | 'pin_wrong'
  | 'tan_required'
  | 'account_locked'
  | 'bank_unreachable'
  | 'bank_error'
  | 'bank_not_configured'
  | 'statement_invalid'
  | 'internal_error';

export type FetchWarning = 'statement_inconsistent' | 'balance_mismatch';

export type Me = { username: string };

export type BankStatus = {
  state: 'unlocked' | 'locked';
  fetching: boolean;
  error: ErrorCode | null;
};

export type AccountFetchState = 'idle' | 'queued' | 'fetching' | 'done' | 'failed';

export type Account = {
  id: string;
  iban: string;
  name: string;
  product_name: string;
  owner_name: string;
  covered_from: string | null;
  covered_to: string | null;
  fetch: { state: AccountFetchState; error: ErrorCode | null };
  last_run: {
    finished_at: string;
    new_count: number;
    skipped_count: number;
    warning: FetchWarning | null;
  } | null;
  gaps: { start: string; end: string }[];
  balance: {
    /** As booked at the bank. */
    amount: string;
    date: string;
    /** Sum of the transactions the bank has noted but not booked yet. */
    pending: string;
    /** The booked balance less what is pending. */
    available: string;
  } | null;
  budget_anchor: BudgetAnchor;
  /** Transactions still to be reviewed. */
  review_count: number;
};

export type AccountList = { selected_id: string | null; accounts: Account[] };

export type Fixvar = 'fixed' | 'variable';
export type FixvarStatus = 'uncategorized' | 'suggested' | 'confirmed';
export type Confidence = 'high' | 'medium';
export type BudgetAnchor = 'none' | 'salary' | 'deposit';

/** Still expected: announced by the bank, or fixed by rule and not booked yet. */
export type ExpectedItem = {
  date: string;
  counterparty_name: string;
  amount: string;
  source: 'bank' | 'rule';
  fixed: boolean;
  rule_id: string | null;
  interval: number | null;
};

export type MonthSummary = {
  month: string;
  income: string;
  expense: string;
  diff: string;
  complete: boolean;
  /** Only for the current month. */
  pending_income?: string | null;
  pending_expense?: string | null;
  forecast?: string | null;
  pending_items?: ExpectedItem[] | null;
};

export type Transaction = {
  id: string;
  booking_date: string;
  value_date: string | null;
  amount: string;
  currency: string;
  counterparty_name: string;
  counterparty_iban: string | null;
  purpose: string;
  posting_text: string;
  card_payment: boolean;
  balance_after: string | null;
  fixvar: Fixvar | null;
  fixvar_status: FixvarStatus;
  fixvar_confidence: Confidence | null;
  rule_id: string | null;
  manual_override: boolean;
};

/** single: this transaction only; future: the rule of its counterparty; all: also past ones. */
export type Scope = 'single' | 'future' | 'all';

export type ReviewItem = {
  id: string;
  booking_date: string;
  amount: string;
  counterparty_name: string;
  purpose: string;
  fixvar: Fixvar | null;
  fixvar_status: FixvarStatus;
  fixvar_confidence: Confidence | null;
};

/** Incoming or outgoing: decisions and rules apply to one direction only. */
export type Direction = 'in' | 'out';

export type ReviewGroup = {
  key: string;
  direction: Direction;
  counterparty_name: string;
  suggestion: Fixvar | null;
  confidence: Confidence | null;
  count: number;
  items: ReviewItem[];
};

export type Review = { count: number; groups: ReviewGroup[] };
export type Decision = 'accept' | 'fixed' | 'variable' | 'none';

export type Rule = {
  id: string;
  value: Fixvar;
  direction: Direction;
  counterparty_name: string;
  match_creditor_id: string | null;
  match_iban: string | null;
  match_name: string;
  match_purpose_keyword: string | null;
  transaction_count: number;
  created_at: string;
};

export type Allowance = {
  anchor: BudgetAnchor;
  today: string;
  start: string | null;
  end: string | null;
  end_estimated: boolean | null;
  carried_over: string | null;
  fixed_income: string | null;
  fixed_expense: string | null;
  available: string | null;
  spent: string | null;
  remaining: string | null;
  days_left: number | null;
  weekly: string | null;
  spent_this_week: string | null;
  expected: ExpectedItem[];
  non_monthly: { counterparty_name: string; amount: string; interval: number; next_due: string }[];
};

export type PendingTransaction = {
  id: string;
  booking_date: string;
  amount: string;
  counterparty_name: string;
  purpose: string;
};

export type TransactionList = {
  items: Transaction[];
  total: number;
  page: number;
  page_size: number;
  pending: PendingTransaction[];
};

export type ImportStatus = 'new' | 'imported' | 'already_imported' | 'rejected';
export type RejectReason =
  | 'too_large'
  | 'unreadable'
  | 'unknown_layout'
  | 'not_balanced'
  | 'outside_period'
  | 'unknown_account';
export type StatementKind = 'month' | 'year';

/** A transaction of a statement that a fetch already delivered with other texts. */
export type ToleranceMatch = {
  booking_date: string;
  amount: string;
  statement_name: string;
  statement_purpose: string;
  fetched_name: string;
  fetched_purpose: string;
};

/** The check or import of one statement file. */
export type StatementResult = {
  file_name: string;
  status: ImportStatus;
  reason: RejectReason | null;
  account_id: string | null;
  account_name: string | null;
  iban: string | null;
  kind: StatementKind | null;
  number: number | null;
  period_start: string | null;
  period_end: string | null;
  opening_balance: string | null;
  closing_balance: string | null;
  balanced: boolean | null;
  transaction_count: number | null;
  new_count: number;
  known_count: number;
  matches: ToleranceMatch[];
};

export type StoredStatement = {
  id: string;
  kind: StatementKind;
  number: number;
  period_start: string;
  period_end: string;
  opening_balance: string;
  closing_balance: string;
  transaction_count: number;
  imported_at: string;
  chain_broken: boolean;
};

export type Kind = 'all' | 'income' | 'expense';
export type SortField = 'booking_date' | 'amount' | 'counterparty_name';

export type TransactionQuery = {
  accountId: string;
  month?: string;
  fromDate?: string;
  toDate?: string;
  type?: Kind;
  q?: string;
  sort?: SortField;
  order?: 'asc' | 'desc';
  page?: number;
  pageSize?: number;
};

/** An error answer of the backend; `code` is a key for the translated message. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string) {
    super(`API request failed with status ${status}: ${code}`);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    // FormData sets its own multipart content type.
    headers: typeof init?.body === 'string' ? { 'Content-Type': 'application/json' } : undefined,
  });
  if (!response.ok) {
    let code = 'unknown';
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === 'string') {
        code = body.detail;
      }
    } catch {
      // Not JSON, e.g. a proxy error page.
    }
    throw new ApiError(response.status, code);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export async function fetchHealth(): Promise<Health> {
  const response = await fetch('/api/health');
  if (!response.ok && response.status !== 503) {
    throw new Error(`Health check failed with status ${response.status}`);
  }
  return (await response.json()) as Health;
}

export async function getMe(): Promise<Me | null> {
  try {
    return await request<Me>('/api/auth/me');
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      return null;
    }
    throw error;
  }
}

export function login(username: string, password: string, code: string): Promise<void> {
  return post('/api/auth/login', { username, password, code });
}

export function logout(): Promise<void> {
  return post('/api/auth/logout');
}

export function getBankStatus(): Promise<BankStatus> {
  return request('/api/bank/status');
}

export function unlockBank(pin: string): Promise<{ result: string }> {
  return post('/api/bank/unlock', { pin });
}

export function lockBank(): Promise<void> {
  return post('/api/bank/lock');
}

export function startFetch(): Promise<{ result: string }> {
  return post('/api/fetch');
}

export function getAccounts(): Promise<AccountList> {
  return request('/api/accounts');
}

export function selectAccount(accountId: string): Promise<void> {
  return request('/api/session/account', {
    method: 'PUT',
    body: JSON.stringify({ account_id: accountId }),
  });
}

export function getMonthlySummary(
  accountId: string,
  from: string,
  to: string,
): Promise<MonthSummary[]> {
  const params = new URLSearchParams({ account_id: accountId, from, to });
  return request(`/api/summary/monthly?${params.toString()}`);
}

export function getTransactions(query: TransactionQuery): Promise<TransactionList> {
  const params = new URLSearchParams({ account_id: query.accountId });
  const optional: Record<string, string | number | undefined> = {
    month: query.month,
    from_date: query.fromDate,
    to_date: query.toDate,
    type: query.type,
    q: query.q,
    sort: query.sort,
    order: query.order,
    page: query.page,
    page_size: query.pageSize,
  };
  for (const [key, value] of Object.entries(optional)) {
    if (value !== undefined && value !== '') {
      params.set(key, String(value));
    }
  }
  return request(`/api/transactions?${params.toString()}`);
}

function uploadStatements(path: string, files: File[]): Promise<StatementResult[]> {
  const body = new FormData();
  for (const file of files) {
    body.append('files', file);
  }
  return request(path, { method: 'POST', body });
}

export function previewStatements(files: File[]): Promise<StatementResult[]> {
  return uploadStatements('/api/statements/preview', files);
}

export function importStatements(files: File[]): Promise<StatementResult[]> {
  return uploadStatements('/api/statements', files);
}

export function getStatements(accountId: string): Promise<StoredStatement[]> {
  const params = new URLSearchParams({ account_id: accountId });
  return request(`/api/statements?${params.toString()}`);
}

export function changeFixvar(transactionId: string, value: Fixvar, scope: Scope): Promise<void> {
  return request(`/api/transactions/${transactionId}/fixvar`, {
    method: 'PUT',
    body: JSON.stringify({ value, scope }),
  });
}

export function getReview(accountId: string): Promise<Review> {
  const params = new URLSearchParams({ account_id: accountId });
  return request(`/api/review?${params.toString()}`);
}

export function decide(
  accountId: string,
  keys: string[],
  decision: Decision,
): Promise<{ decided: number }> {
  return post('/api/review/decide', { account_id: accountId, keys, decision });
}

export function getRules(accountId: string): Promise<Rule[]> {
  const params = new URLSearchParams({ account_id: accountId });
  return request(`/api/rules?${params.toString()}`);
}

export function updateRule(
  ruleId: string,
  change: { value: Fixvar; keyword: string | null; scope: Exclude<Scope, 'single'> },
): Promise<void> {
  return request(`/api/rules/${ruleId}`, { method: 'PATCH', body: JSON.stringify(change) });
}

export function deleteRule(ruleId: string): Promise<void> {
  return request(`/api/rules/${ruleId}`, { method: 'DELETE' });
}

export function getAllowance(accountId: string, day?: string): Promise<Allowance> {
  const params = new URLSearchParams({ account_id: accountId });
  if (day) {
    params.set('day', day);
  }
  return request(`/api/allowance?${params.toString()}`);
}

export type FixedCost = {
  rule_id: string;
  counterparty_name: string;
  /** Amount of the last booking. */
  amount: string;
  /** Months between two bookings. */
  interval: number;
  /** The share per month: the amount divided by the interval. */
  monthly: string;
  last_booking: string;
  next_due: string;
};

/** The fixed income and expenses that currently apply, per month. */
export type FixedCosts = {
  income: string;
  /** Positive. */
  expense: string;
  difference: string;
  items: FixedCost[];
};

export function getFixedCosts(accountId: string): Promise<FixedCosts> {
  return request(`/api/fixed-costs?${new URLSearchParams({ account_id: accountId }).toString()}`);
}

export function setBudgetAnchor(accountId: string, anchor: BudgetAnchor): Promise<void> {
  return request(`/api/accounts/${accountId}/budget-anchor`, {
    method: 'PUT',
    body: JSON.stringify({ anchor }),
  });
}
