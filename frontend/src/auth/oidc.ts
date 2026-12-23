import {
  InMemoryWebStorage,
  UserManager,
  WebStorageStateStore,
  type User,
  type UserManagerSettings,
} from 'oidc-client-ts';

export const CLIENT_ID = 'ri-eligibility-web';
export const CALLBACK_PATH = '/signed-in';

/** The identity provider's issuer. Defaults to Keycloak on the same origin at /auth. */
export function authority(origin: string = window.location.origin): string {
  return import.meta.env.VITE_OIDC_AUTHORITY ?? `${origin}/auth/realms/ri-eligibility`;
}

/** What the app needs from the OIDC client; tests supply a fake. */
export interface AuthManager {
  getUser(): Promise<User | null>;
  /** ``prompt: 'login'`` signs in afresh, even while the identity provider's session lasts. */
  signinRedirect(returnTo: string, prompt?: 'login'): Promise<void>;
  signinRedirectCallback(): Promise<User>;
  signoutRedirect(): Promise<void>;
  removeUser(): Promise<void>;
  onUserLoaded(listener: (user: User) => void): () => void;
  onUserUnloaded(listener: () => void): () => void;
}

/**
 * Authorization code + PKCE against a public client. Tokens are kept in memory only (never in
 * localStorage or sessionStorage), so a script injected into the page cannot read a stored
 * token. After a reload the app shows as signed out, and "Sign in" completes without a password
 * while the identity provider's own session is still alive.
 */
export function managerSettings(origin: string = window.location.origin): UserManagerSettings {
  return {
    authority: authority(origin),
    client_id: CLIENT_ID,
    redirect_uri: `${origin}${CALLBACK_PATH}`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: 'code',
    scope: 'openid',
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    // The pending sign-in (PKCE verifier) must survive the redirect: keep it to this tab only.
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: true,
  };
}

export function createAuthManager(origin: string = window.location.origin): AuthManager {
  const manager = new UserManager(managerSettings(origin));
  return {
    getUser: () => manager.getUser(),
    signinRedirect: (returnTo, prompt) =>
      manager.signinRedirect(prompt ? { url_state: returnTo, prompt } : { url_state: returnTo }),
    signinRedirectCallback: () => manager.signinRedirectCallback(),
    signoutRedirect: () => manager.signoutRedirect(),
    removeUser: () => manager.removeUser(),
    onUserLoaded: (listener) => {
      manager.events.addUserLoaded(listener);
      return () => manager.events.removeUserLoaded(listener);
    },
    onUserUnloaded: (listener) => {
      manager.events.addUserUnloaded(listener);
      return () => manager.events.removeUserUnloaded(listener);
    },
  };
}
