import type { User } from 'oidc-client-ts';
import { useEffect, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';

import { onSecondFactorRequired } from '../lib/api';
import { CALLBACK_PATH, type AuthManager } from './oidc';
import { AuthContext, type AuthState, type AuthStatus } from './useAuth';

/**
 * Set while this tab signs in afresh because the API wanted a second factor (RFC 9470), so that
 * it asks only once: if the API still refuses, the user is signed out and told why. Only a flag:
 * never a token.
 */
export const SECOND_FACTOR_ASKED = 'rie.second-factor-asked';

/**
 * Set while this tab is signed out for inactivity: the sign-out leaves the app for the identity
 * provider and comes back, and the notice must survive the trip. Only a flag: never a token.
 */
export const SIGNED_OUT_IDLE = 'rie.signed-out-idle';

/** Sign out after 15 minutes without interaction (ARC-AMPE AC-11/AC-12). */
export const IDLE_MS = 15 * 60 * 1000;
const ACTIVITY_EVENTS = ['mousedown', 'keydown', 'touchstart', 'scroll'] as const;

// The sign-in callback must be exchanged exactly once, even when React (StrictMode) runs the
// effect twice: the second exchange would fail because the code is single-use.
const callbacks = new WeakMap<AuthManager, Promise<User>>();
function completeSignIn(manager: AuthManager): Promise<User> {
  let pending = callbacks.get(manager);
  if (!pending) {
    pending = manager.signinRedirectCallback();
    callbacks.set(manager, pending);
  }
  return pending;
}

export function AuthProvider({
  manager,
  idleMs = IDLE_MS,
  children,
}: {
  manager: AuthManager;
  idleMs?: number;
  children: ReactNode;
}) {
  const navigate = useNavigate();
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [notice, setNotice] = useState<AuthState['notice']>(() => {
    if (window.sessionStorage.getItem(SIGNED_OUT_IDLE) === null) return null;
    window.sessionStorage.removeItem(SIGNED_OUT_IDLE);
    return 'idle';
  });

  useEffect(() => {
    let active = true;
    const onCallback = window.location.pathname === CALLBACK_PATH;
    const loaded = onCallback ? completeSignIn(manager) : manager.getUser();
    loaded
      .then((u) => {
        if (!active) return;
        setUser(u);
        setStatus(u ? 'signedIn' : 'signedOut');
        if (onCallback) {
          const returnTo = typeof u?.url_state === 'string' ? u.url_state : '/';
          // Only ever return to a path in this app, never an outside URL.
          void navigate(returnTo.startsWith('/') && !returnTo.startsWith('//') ? returnTo : '/', {
            replace: true,
          });
        }
      })
      .catch(() => {
        if (!active) return;
        setStatus('signedOut');
        setNotice('failed');
        if (onCallback) void navigate('/', { replace: true });
      });
    const offLoaded = manager.onUserLoaded((u) => {
      setUser(u);
      setStatus('signedIn');
    });
    const offUnloaded = manager.onUserUnloaded(() => {
      setUser(null);
      setStatus('signedOut');
    });
    return () => {
      active = false;
      offLoaded();
      offUnloaded();
    };
  }, [manager, navigate]);

  // Someone who has just set up an authenticator signed in without using it, so the API asks
  // for a sign-in that does; the identity provider asks for the password and then the code.
  useEffect(() => {
    onSecondFactorRequired(() => {
      if (window.sessionStorage.getItem(SECOND_FACTOR_ASKED) === null) {
        window.sessionStorage.setItem(SECOND_FACTOR_ASKED, '1');
        void manager.signinRedirect(window.location.pathname, 'login');
        return;
      }
      window.sessionStorage.removeItem(SECOND_FACTOR_ASKED);
      void manager.removeUser();
      setUser(null);
      setStatus('signedOut');
      setNotice('secondFactor');
    });
    return () => onSecondFactorRequired(null);
  }, [manager]);

  useEffect(() => {
    if (status !== 'signedIn') return;
    let timer = window.setTimeout(expire, idleMs);
    // The identity provider's session ends too: forgetting the token in this page alone would let
    // anyone at the desk click "Sign in" and be let back in without a password or second factor,
    // since silent renewal kept that session alive while nobody was there (AC-11). If the
    // provider can't be reached, the token is still forgotten here.
    function expire() {
      window.sessionStorage.setItem(SIGNED_OUT_IDLE, '1');
      setUser(null);
      setStatus('signedOut');
      setNotice('idle');
      manager.signoutRedirect().catch(() => manager.removeUser());
    }
    function activity() {
      window.clearTimeout(timer);
      timer = window.setTimeout(expire, idleMs);
    }
    for (const e of ACTIVITY_EVENTS) window.addEventListener(e, activity, { passive: true });
    return () => {
      window.clearTimeout(timer);
      for (const e of ACTIVITY_EVENTS) window.removeEventListener(e, activity);
    };
  }, [status, idleMs, manager]);

  const value: AuthState = {
    status,
    user,
    notice,
    signIn: (returnTo = window.location.pathname) => {
      setNotice(null);
      window.sessionStorage.removeItem(SECOND_FACTOR_ASKED);
      void manager.signinRedirect(returnTo);
    },
    signOut: () => {
      window.sessionStorage.removeItem(SECOND_FACTOR_ASKED);
      void manager.signoutRedirect();
    },
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
