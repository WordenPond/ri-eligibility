const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api';

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function apiGet<T>(path: string, init?: RequestInit, token?: string): Promise<T> {
  const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { Accept: 'application/json', ...auth, ...init?.headers },
    credentials: 'include',
  });
  if (!resp.ok) {
    throw new ApiError(resp.status, `GET ${path} failed with ${resp.status}`);
  }
  return (await resp.json()) as T;
}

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
