import { QueryClient } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import App from './App';
import { fakeManager, fakeUser } from './test/fakeAuth';

afterEach(() => {
  vi.unstubAllGlobals();
});

function stubHealthy() {
  const fetchMock = vi
    .fn()
    .mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve({ status: 'ok' }) });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

describe('App (root with providers)', () => {
  it('renders the status route with its own QueryClient by default', async () => {
    const fetchMock = stubHealthy();
    render(<App authManager={fakeManager()} />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(fetchMock).toHaveBeenCalledWith('/api/healthz', expect.anything());
  });

  it('uses an injected QueryClient (cached data is served without fetching)', async () => {
    const fetchMock = stubHealthy();
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    client.setQueryData(['health'], { status: 'ok' });
    render(<App queryClient={client} authManager={fakeManager()} />);
    expect(screen.getByRole('status')).toHaveTextContent('Online');
    expect(fetchMock).not.toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
  });

  it('reports unavailable when the API returns a non-ok status body', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ status: 'degraded' }),
      }),
    );
    render(<App authManager={fakeManager()} />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unavailable'));
  });

  it('shows a holding message on the sign-in callback until the exchange finishes', async () => {
    stubHealthy();
    window.history.replaceState(null, '', '/signed-in?code=x&state=y');
    let finish: (u: ReturnType<typeof fakeUser>) => void = () => undefined;
    const manager = fakeManager({ callback: new Promise((r) => (finish = r)) });
    render(<App authManager={manager} />);
    expect(screen.getByRole('status')).toHaveTextContent('Signing you in…');
    finish(fakeUser({ url_state: '/account', profile: { sub: 'user-0002' } as never }));
    // Without a username the header falls back to "(none)".
    expect(await screen.findByRole('link', { name: 'Signed in as (none)' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/account');
    window.history.replaceState(null, '', '/');
  });

  it('builds a real OIDC manager when none is injected', async () => {
    stubHealthy();
    render(<App />);
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument();
  });
});
