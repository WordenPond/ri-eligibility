const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api';

/** One entry of a FastAPI 422 response. The submitted value it may echo is never kept. */
export interface ApiIssue {
  loc: (string | number)[];
  msg: string;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly issues: ApiIssue[] = [],
  ) {
    super(message);
  }
}

async function readIssues(resp: Response): Promise<ApiIssue[]> {
  const body = (await resp.json().catch(() => null)) as { detail?: unknown } | null;
  if (!Array.isArray(body?.detail)) return [];
  return (body.detail as ApiIssue[]).map(({ loc, msg }) => ({ loc, msg }));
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
    credentials: 'include',
  });
  if (!resp.ok) {
    const issues = resp.status === 422 ? await readIssues(resp) : [];
    throw new ApiError(resp.status, `${method} ${path} failed with ${resp.status}`, issues);
  }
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

export interface Health {
  status: string;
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
