import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError, apiGet, getHealth, getMe } from './api';

function stubFetch(response: { ok: boolean; status: number; body?: unknown }) {
  const fetchMock = vi.fn().mockResolvedValue({
    ok: response.ok,
    status: response.status,
    json: () => Promise.resolve(response.body),
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('apiGet', () => {
  it('calls the /api base path with JSON accept header and cookies, returning the body', async () => {
    const fetchMock = stubFetch({ ok: true, status: 200, body: { status: 'ok' } });
    await expect(getHealth()).resolves.toEqual({ status: 'ok' });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/healthz');
    expect(init.credentials).toBe('include');
    expect(init.headers).toEqual({ Accept: 'application/json' });
  });

  it('merges caller headers without dropping Accept', async () => {
    const fetchMock = stubFetch({ ok: true, status: 200, body: [] });
    await apiGet('/x', { headers: { 'X-Request-ID': 'abc' } });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.headers).toEqual({ Accept: 'application/json', 'X-Request-ID': 'abc' });
  });

  it('throws ApiError carrying the HTTP status on non-2xx responses', async () => {
    stubFetch({ ok: false, status: 503 });
    const err = await apiGet('/readyz').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(503);
    expect((err as ApiError).message).toBe('GET /readyz failed with 503');
  });

  it('propagates network failures', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('network down')));
    await expect(getHealth()).rejects.toThrow('network down');
  });
});

describe('getMe', () => {
  it('sends the bearer token, keeping Accept', async () => {
    const fetchMock = stubFetch({ ok: true, status: 200, body: { subject: 's' } });
    await expect(getMe('tok')).resolves.toEqual({ subject: 's' });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/v1/me');
    expect(init.headers).toEqual({ Accept: 'application/json', Authorization: 'Bearer tok' });
  });
});
