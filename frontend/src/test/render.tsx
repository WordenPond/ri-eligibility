import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import axe from 'axe-core';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router-dom';

import { AuthProvider } from '../auth/AuthProvider';
import type { AuthManager } from '../auth/oidc';
import { fakeManager } from './fakeAuth';

export function renderWithProviders(
  ui: ReactElement,
  { manager = fakeManager(), path = '/' }: { manager?: AuthManager; path?: string } = {},
) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const rendered = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider manager={manager}>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { queryClient, ...rendered };
}

/** Runs axe-core WCAG 2.1 A/AA rules and returns violations. */
export async function axeViolations(container: Element) {
  const results = await axe.run(container, {
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
    rules: { 'color-contrast': { enabled: false } }, // jsdom cannot compute styles
  });
  return results.violations;
}
