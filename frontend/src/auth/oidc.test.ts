import { InMemoryWebStorage, User, UserManager, type UserManagerEvents } from 'oidc-client-ts';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { authority, createAuthManager, managerSettings } from './oidc';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe('OIDC client configuration', () => {
  it('defaults to Keycloak on the same origin', () => {
    expect(authority('https://app.example')).toBe('https://app.example/auth/realms/ri-eligibility');
    expect(authority()).toBe(`${window.location.origin}/auth/realms/ri-eligibility`);
  });

  it('honours VITE_OIDC_AUTHORITY (the dev stack runs Keycloak on its own port)', () => {
    vi.stubEnv('VITE_OIDC_AUTHORITY', 'http://localhost:8081/realms/ri-eligibility');
    expect(authority('https://app.example')).toBe('http://localhost:8081/realms/ri-eligibility');
  });

  it('uses the authorization code flow with a public client and in-memory token storage', () => {
    const s = managerSettings('https://app.example');
    expect(s).toMatchObject({
      authority: 'https://app.example/auth/realms/ri-eligibility',
      client_id: 'ri-eligibility-web',
      redirect_uri: 'https://app.example/signed-in',
      post_logout_redirect_uri: 'https://app.example/',
      response_type: 'code',
      scope: 'openid',
    });
    expect(s).not.toHaveProperty('client_secret');
    const store = (s.userStore as unknown as { _store: unknown })._store;
    expect(store).toBeInstanceOf(InMemoryWebStorage);
    const pending = (s.stateStore as unknown as { _store: unknown })._store;
    expect(pending).toBe(window.sessionStorage);
  });

  it('keeps nothing in localStorage or sessionStorage', async () => {
    const before = [localStorage.length, sessionStorage.length];
    const manager = new UserManager(managerSettings('https://app.example'));
    await manager.storeUser({
      access_token: 't',
      toStorageString: () => '{"access_token":"t"}',
    } as never);
    expect([localStorage.length, sessionStorage.length]).toEqual(before);
  });

  it('delegates every operation to oidc-client-ts', async () => {
    const user = { access_token: 't' };
    const getUser = vi.spyOn(UserManager.prototype, 'getUser').mockResolvedValue(user as never);
    const redirect = vi.spyOn(UserManager.prototype, 'signinRedirect').mockResolvedValue();
    const callback = vi
      .spyOn(UserManager.prototype, 'signinRedirectCallback')
      .mockResolvedValue(user as never);
    const signout = vi.spyOn(UserManager.prototype, 'signoutRedirect').mockResolvedValue();
    const remove = vi.spyOn(UserManager.prototype, 'removeUser').mockResolvedValue();
    const manager = createAuthManager('https://app.example');

    await expect(manager.getUser()).resolves.toBe(user);
    await manager.signinRedirect('/account');
    expect(redirect).toHaveBeenCalledWith({ url_state: '/account' });
    await manager.signinRedirect('/tasks', 'login');
    expect(redirect).toHaveBeenLastCalledWith({ url_state: '/tasks', prompt: 'login' });
    await expect(manager.signinRedirectCallback()).resolves.toBe(user);
    await manager.signoutRedirect();
    await manager.removeUser();
    // getUser is also called by the library itself (silent renew), so only presence is checked.
    expect(getUser).toHaveBeenCalled();
    expect([callback, signout, remove].map((m) => m.mock.calls.length)).toEqual([1, 1, 1]);
  });

  it('delivers user events to subscribers until they unsubscribe', async () => {
    const getter = vi.spyOn(UserManager.prototype, 'events', 'get');
    const manager = createAuthManager('https://app.example');
    const loaded = vi.fn();
    const unloaded = vi.fn();
    const offLoaded = manager.onUserLoaded(loaded);
    const offUnloaded = manager.onUserUnloaded(unloaded);
    const events = getter.mock.results.at(-1)?.value as UserManagerEvents;
    const user = new User({ access_token: 't', token_type: 'Bearer', profile: {} as never });

    await events.load(user);
    await events.unload();
    expect(loaded).toHaveBeenCalledWith(user);
    expect(unloaded).toHaveBeenCalledOnce();

    offLoaded();
    offUnloaded();
    await events.load(user);
    await events.unload();
    expect(loaded).toHaveBeenCalledOnce();
    expect(unloaded).toHaveBeenCalledOnce();
  });
});
