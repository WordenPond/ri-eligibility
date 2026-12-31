const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api';

/** One entry of a FastAPI error response. The submitted value it may echo is never kept. */
export interface ApiIssue {
  type: string;
  loc: (string | number)[];
  msg: string;
  /** Where someone already belongs, when adding them to an organization is refused. */
  organization?: { id: string; name: string };
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly issues: ApiIssue[] = [],
    /** The one code the API refused with, when it gave that and no list of issues. */
    public readonly code: string | null = null,
  ) {
    super(message);
  }
}

async function readRefusal(resp: Response): Promise<[ApiIssue[], string | null]> {
  const body = (await resp.json().catch(() => null)) as { detail?: unknown } | null;
  const detail = body?.detail;
  if (Array.isArray(detail)) {
    const issues = (detail as ApiIssue[]).map(({ type, loc, msg, organization }) =>
      organization ? { type, loc, msg, organization } : { type, loc, msg },
    );
    return [issues, null];
  }
  const code = typeof detail === 'string' ? detail : (detail as ApiIssue | undefined)?.type;
  // A sentence is no code.
  return [[], code && /^[a-z][a-z0-9_]*$/.test(code) ? code : null];
}

/**
 * RFC 9470: the API wants the user signed in with a second factor (a passkey or an
 * authenticator code), which this token doesn't show. The auth provider listens and asks the
 * identity provider for a fresh sign-in.
 */
let secondFactorListener: (() => void) | null = null;

export function onSecondFactorRequired(listener: (() => void) | null): void {
  secondFactorListener = listener;
}

export function asksForSecondFactor(resp: Response): boolean {
  if (resp.status !== 401) return false;
  // A real response always has headers; a stand-in in a test may not.
  const headers = resp.headers as Headers | undefined;
  const challenge = headers?.get('WWW-Authenticate') ?? '';
  return challenge.includes('error="insufficient_user_authentication"');
}

async function request<T>(
  method: string,
  path: string,
  init: RequestInit,
  token?: string,
): Promise<T> {
  const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { Accept: 'application/json', ...auth, ...init.headers },
    // The API is authorized by the bearer token alone: never send the origin's cookies with it.
    credentials: 'omit',
  });
  if (!resp.ok) {
    if (asksForSecondFactor(resp)) secondFactorListener?.();
    const message = `${method} ${path} failed with ${resp.status}`;
    throw new ApiError(resp.status, message, ...(await readRefusal(resp)));
  }
  // 204: nothing to read.
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export const apiGet = <T>(path: string, init: RequestInit = {}, token?: string): Promise<T> =>
  request<T>('GET', path, init, token);

export const apiPost = <T>(path: string, body: unknown, token: string): Promise<T> =>
  request<T>(
    'POST',
    path,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    token,
  );

export const apiPut = <T>(path: string, body: unknown, token: string): Promise<T> =>
  request<T>(
    'PUT',
    path,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    token,
  );

export const apiPatch = <T>(path: string, body: unknown, token: string): Promise<T> =>
  request<T>(
    'PATCH',
    path,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    token,
  );

export interface Health {
  status: string;
  /** Whether it may decide with policy figures that nobody has reviewed. */
  demo_mode: boolean;
}

export const getHealth = (): Promise<Health> => apiGet<Health>('/healthz');

export interface Me {
  subject: string;
  username: string | null;
  roles: string[];
  permissions: string[];
  purposes: string[];
}

export const getMe = (token: string): Promise<Me> => apiGet<Me>('/v1/me', undefined, token);
