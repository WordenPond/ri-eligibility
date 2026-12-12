import type { User } from 'oidc-client-ts';
import { vi } from 'vitest';

import type { AuthManager } from '../auth/oidc';

/** A synthetic signed-in user (only the fields the app reads). */
export function fakeUser(overrides: Partial<User> = {}): User {
  return {
    access_token: 'synthetic-access-token',
    profile: { sub: 'user-0001', preferred_username: 'worker1' },
    url_state: undefined,
    ...overrides,
  } as unknown as User;
}

export interface FakeManager extends AuthManager {
  emitLoaded: (user: User) => void;
  emitUnloaded: () => void;
  /** Whether anything is still listening to user events. */
  subscribed: () => boolean;
}

export function fakeManager(
  options: { user?: User | null; callback?: Promise<User> } = {},
): FakeManager {
  let loaded: ((u: User) => void) | null = null;
  let unloaded: (() => void) | null = null;
  return {
    getUser: vi.fn(() => Promise.resolve(options.user ?? null)),
    signinRedirect: vi.fn(() => Promise.resolve()),
    signinRedirectCallback: vi.fn(() => options.callback ?? Promise.resolve(fakeUser())),
    signoutRedirect: vi.fn(() => Promise.resolve()),
    removeUser: vi.fn(() => Promise.resolve()),
    onUserLoaded: vi.fn((l: (u: User) => void) => {
      loaded = l;
      return () => {
        loaded = null;
      };
    }),
    onUserUnloaded: vi.fn((l: () => void) => {
      unloaded = l;
      return () => {
        unloaded = null;
      };
    }),
    emitLoaded: (u) => loaded?.(u),
    emitUnloaded: () => unloaded?.(),
    subscribed: () => loaded !== null || unloaded !== null,
  };
}
