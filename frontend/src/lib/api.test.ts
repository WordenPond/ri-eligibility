import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError, apiGet, apiPost, getHealth, getMe, onSecondFactorRequired } from './api';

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

describe('apiPost', () => {
  it('sends JSON with the bearer token and returns the body', async () => {
    const fetchMock = stubFetch({ ok: true, status: 201, body: { id: 1 } });
    await expect(apiPost('/x', { a: '1.50' }, 'tok')).resolves.toEqual({ id: 1 });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/x');
    expect(init.method).toBe('POST');
    expect(init.body).toBe('{"a":"1.50"}');
    expect(init.headers).toEqual({
      Accept: 'application/json',
      Authorization: 'Bearer tok',
      'Content-Type': 'application/json',
    });
  });

  it('keeps what, where and why of a 422, but not the submitted value it echoes', async () => {
    const issue = { loc: ['body', 'a'], msg: 'Not a number', type: 'x', input: 'private' };
    stubFetch({ ok: false, status: 422, body: { detail: [issue] } });
    const err = (await apiPost('/x', {}, 'tok').catch((e: unknown) => e)) as ApiError;
    expect(err.message).toBe('POST /x failed with 422');
    expect(err.issues).toEqual([{ type: 'x', loc: ['body', 'a'], msg: 'Not a number' }]);
    expect(JSON.stringify(err)).not.toContain('private');
  });

  it('has no issues when a 422 has another shape or is not JSON', async () => {
    stubFetch({ ok: false, status: 422, body: { detail: 'nope' } });
    await expect(apiPost('/x', {}, 'tok')).rejects.toMatchObject({ status: 422, issues: [] });
    const json = () => Promise.reject(new SyntaxError('not JSON'));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 422, json }));
    await expect(apiPost('/x', {}, 'tok')).rejects.toMatchObject({ status: 422, issues: [] });
  });
});

describe('a second factor (RFC 9470)', () => {
  function refuse(challenge: string | null) {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        headers: new Headers(challenge ? { 'WWW-Authenticate': challenge } : {}),
        json: () => Promise.resolve({ detail: 'Sign in with a second factor' }),
      }),
    );
  }

  afterEach(() => onSecondFactorRequired(null));

  it('tells the listener when the API asks for one, and still fails the call', async () => {
    const listener = vi.fn();
    onSecondFactorRequired(listener);
    refuse('Bearer error="insufficient_user_authentication", error_description="x"');
    await expect(apiGet('/v1/me', {}, 't')).rejects.toMatchObject({ status: 401 });
    expect(listener).toHaveBeenCalledOnce();
  });

  it.each([['Bearer'], [null], ['Bearer error="invalid_token"']])(
    'leaves any other 401 alone (%s)',
    async (challenge) => {
      const listener = vi.fn();
      onSecondFactorRequired(listener);
      refuse(challenge);
      await expect(apiGet('/v1/me', {}, 't')).rejects.toBeInstanceOf(ApiError);
      expect(listener).not.toHaveBeenCalled();
    },
  );

  it('asks nobody when nobody listens', async () => {
    refuse('Bearer error="insufficient_user_authentication"');
    await expect(apiGet('/v1/me', {}, 't')).rejects.toMatchObject({ status: 401 });
  });
});
