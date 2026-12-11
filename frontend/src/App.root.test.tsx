import { QueryClient } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import App from './App';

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
    render(<App />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(fetchMock).toHaveBeenCalledWith('/api/healthz', expect.anything());
  });

  it('uses an injected QueryClient (cached data is served without fetching)', async () => {
    const fetchMock = stubHealthy();
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
    client.setQueryData(['health'], { status: 'ok' });
    render(<App queryClient={client} />);
    expect(screen.getByRole('status')).toHaveTextContent('Online');
    expect(fetchMock).not.toHaveBeenCalled();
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
    render(<App />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unavailable'));
  });
});
