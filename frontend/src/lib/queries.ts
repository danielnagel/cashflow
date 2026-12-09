import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  changeFixvar,
  decide,
  deleteRule,
  getAccounts,
  getAllowance,
  getFixedCosts,
  getReview,
  getRules,
  setBudgetAnchor,
  updateRule,
  getBankStatus,
  getMe,
  getMonthlySummary,
  getStatements,
  getTransactions,
  lockBank,
  login,
  logout,
  selectAccount,
  startFetch,
  unlockBank,
  type BudgetAnchor,
  type Decision,
  type Fixvar,
  type Scope,
  type TransactionQuery,
} from '@/lib/api';

const POLL_INTERVAL = 1000;

export const keys = {
  me: ['me'] as const,
  bankStatus: ['bank-status'] as const,
  accounts: ['accounts'] as const,
  summary: ['summary'] as const,
  transactions: ['transactions'] as const,
  statements: ['statements'] as const,
  review: ['review'] as const,
  rules: ['rules'] as const,
  allowance: ['allowance'] as const,
  fixedCosts: ['fixedCosts'] as const,
};

export function useMe() {
  return useQuery({ queryKey: keys.me, queryFn: getMe });
}

export function useBankStatus() {
  return useQuery({
    queryKey: keys.bankStatus,
    queryFn: getBankStatus,
    refetchInterval: (query) => (query.state.data?.fetching ? POLL_INTERVAL : false),
  });
}

export function useAccounts(fetching: boolean) {
  return useQuery({
    queryKey: keys.accounts,
    queryFn: getAccounts,
    refetchInterval: (query) => {
      const updating = query.state.data?.accounts.some(
        (a) => a.fetch.state === 'queued' || a.fetch.state === 'fetching',
      );
      return fetching || updating ? POLL_INTERVAL : false;
    },
  });
}

export function useMonthlySummary(accountId: string, from: string, to: string) {
  return useQuery({
    queryKey: [...keys.summary, accountId, from, to],
    queryFn: () => getMonthlySummary(accountId, from, to),
    placeholderData: keepPreviousData,
  });
}

export function useTransactions(query: TransactionQuery, enabled = true) {
  return useQuery({
    queryKey: [...keys.transactions, query],
    queryFn: () => getTransactions(query),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useStatements(accountId: string) {
  return useQuery({
    queryKey: [...keys.statements, accountId],
    queryFn: () => getStatements(accountId),
  });
}

export function useLogin() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (credentials: { username: string; password: string; code: string }) =>
      login(credentials.username, credentials.password, credentials.code),
    onSuccess: () => client.invalidateQueries(),
  });
}

export function useLogout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: logout,
    onSuccess: () => {
      client.setQueryData(keys.me, null);
      client.removeQueries({ predicate: (query) => query.queryKey[0] !== keys.me[0] });
    },
  });
}

/** Mutations that change the bank state; all of them refresh status and accounts. */
function useBankMutation<T>(mutationFn: (value: T) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn,
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.bankStatus }),
        client.invalidateQueries({ queryKey: keys.accounts }),
      ]),
  });
}

export function useUnlock() {
  return useBankMutation((pin: string) => unlockBank(pin));
}

export function useLock() {
  return useBankMutation(() => lockBank());
}

export function useStartFetch() {
  return useBankMutation(() => startFetch());
}

export function useSelectAccount() {
  return useBankMutation((accountId: string) => selectAccount(accountId));
}

export function useReview(accountId: string) {
  return useQuery({ queryKey: [...keys.review, accountId], queryFn: () => getReview(accountId) });
}

export function useRules(accountId: string) {
  return useQuery({ queryKey: [...keys.rules, accountId], queryFn: () => getRules(accountId) });
}

export function useAllowance(accountId: string, day?: string) {
  return useQuery({
    queryKey: [...keys.allowance, accountId, day ?? 'today'],
    queryFn: () => getAllowance(accountId, day),
    placeholderData: keepPreviousData,
  });
}

export function useFixedCosts(accountId: string) {
  return useQuery({
    queryKey: [...keys.fixedCosts, accountId],
    queryFn: () => getFixedCosts(accountId),
  });
}

/** Decisions about fixed and variable change review, rules, sums and the allowance alike. */
function useClassificationMutation<T>(mutationFn: (value: T) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn,
    onSettled: () =>
      Promise.all(
        [
          keys.review,
          keys.rules,
          keys.transactions,
          keys.summary,
          keys.allowance,
          keys.fixedCosts,
          keys.accounts,
        ].map((queryKey) => client.invalidateQueries({ queryKey })),
      ),
  });
}

export function useDecide(accountId: string) {
  return useClassificationMutation((input: { keys: string[]; decision: Decision }) =>
    decide(accountId, input.keys, input.decision),
  );
}

export function useChangeFixvar() {
  return useClassificationMutation((input: { id: string; value: Fixvar; scope: Scope }) =>
    changeFixvar(input.id, input.value, input.scope),
  );
}

export function useUpdateRule() {
  return useClassificationMutation(
    (input: {
      id: string;
      value: Fixvar;
      keyword: string | null;
      scope: Exclude<Scope, 'single'>;
    }) => updateRule(input.id, { value: input.value, keyword: input.keyword, scope: input.scope }),
  );
}

export function useDeleteRule() {
  return useClassificationMutation((id: string) => deleteRule(id));
}

export function useSetBudgetAnchor(accountId: string) {
  return useClassificationMutation((anchor: BudgetAnchor) => setBudgetAnchor(accountId, anchor));
}
