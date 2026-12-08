import { QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router';
import { vi, type MockInstance } from 'vitest';
import type { Account } from '@/lib/api';
import { createQueryClient } from '@/lib/query-client';

export function renderWithProviders(ui: ReactElement) {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

export type ApiMock = MockInstance<typeof fetch>;

/** Computes the answer from the request, e.g. to tell methods apart. */
export type Responder = (init: RequestInit | undefined) => unknown;

/**
 * Answers fetch calls by path (without query string); unknown paths fail the test. A route given
 * as `respond(…)` computes its answer per request.
 */
export function mockApi(routes: Record<string, unknown>): ApiMock {
  return vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = new URL(
      typeof input === 'string' ? input : input instanceof URL ? input.href : input.url,
      'http://localhost',
    );
    if (!(url.pathname in routes)) {
      return Promise.reject(new Error(`Unexpected request to ${url.pathname}`));
    }
    const route = routes[url.pathname];
    const body = route instanceof Respond ? route.responder(init) : route;
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
  });
}

class Respond {
  constructor(readonly responder: Responder) {}
}

export function respond(responder: Responder): Respond {
  return new Respond(responder);
}

export function account(overrides: Partial<Account> = {}): Account {
  return {
    id: 'checking',
    iban: 'DE94123456780000001234',
    name: 'Girokonto',
    product_name: 'Girokonto',
    owner_name: 'Erika Mustermann',
    covered_from: '2026-08-20',
    covered_to: '2026-11-17',
    fetch: { state: 'idle', error: null },
    last_run: null,
    gaps: [],
    balance: null,
    budget_anchor: 'none',
    review_count: 0,
    ...overrides,
  };
}
