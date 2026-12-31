import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { User } from 'oidc-client-ts';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AuthControls, AuthNotice } from '../components/AuthControls';
import { fakeManager, fakeUser, type FakeManager } from '../test/fakeAuth';
import { renderWithProviders } from '../test/render';
import { apiGet } from '../lib/api';
import { AuthProvider, SECOND_FACTOR_ASKED, SIGNED_OUT_IDLE } from './AuthProvider';
import { useAuth } from './useAuth';

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>;
}

function Probe() {
  const { status } = useAuth();
  return <p data-testid="auth">{status}</p>;
}

function Shell() {
  return (
    <>
      <AuthNotice />
      <AuthControls />
      <Probe />
      <Where />
    </>
  );
}

interface Settle {
  resolve: (u: User | null) => void;
  reject: (e: Error) => void;
}

function deferred(): Settle & { promise: Promise<User | null> } {
  const d = {} as Settle & { promise: Promise<User | null> };
  d.promise = new Promise((resolve, reject) => Object.assign(d, { resolve, reject }));
  return d;
}

function Harness({ manager }: { manager: FakeManager }) {
  return (
    <MemoryRouter>
      <AuthProvider manager={manager}>
        <Shell />
      </AuthProvider>
    </MemoryRouter>
  );
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
  window.sessionStorage.removeItem(SIGNED_OUT_IDLE);
});

describe('AuthProvider', () => {
  it('starts signed out and redirects to the identity provider on sign-in', async () => {
    const manager = fakeManager();
    renderWithProviders(<Shell />, { manager, path: '/account' });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    // The return path is the page the user was on (jsdom's real URL here).
    expect(manager.signinRedirect).toHaveBeenCalledWith('/');
  });

  it('restores a signed-in user and signs out through the identity provider', async () => {
    const manager = fakeManager({ user: fakeUser() });
    renderWithProviders(<Shell />, { manager });
    expect(await screen.findByRole('link', { name: 'Signed in as worker1' })).toHaveAttribute(
      'href',
      '/account',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(manager.signoutRedirect).toHaveBeenCalledOnce();
  });

  it('completes the callback once and returns to the requested page', async () => {
    window.history.replaceState(null, '', '/signed-in?code=x&state=y');
    const manager = fakeManager({ callback: Promise.resolve(fakeUser({ url_state: '/account' })) });
    renderWithProviders(<Shell />, { manager, path: '/signed-in' });
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/account'));
    expect(screen.getByTestId('auth')).toHaveTextContent('signedIn');
    expect(manager.signinRedirectCallback).toHaveBeenCalledOnce();
    expect(manager.getUser).not.toHaveBeenCalled();
  });

  it.each(['https://evil.example/', '//evil.example/x', undefined])(
    'never returns to an outside or missing location (%s)',
    async (state) => {
      window.history.replaceState(null, '', '/signed-in?code=x&state=y');
      const manager = fakeManager({ callback: Promise.resolve(fakeUser({ url_state: state })) });
      renderWithProviders(<Shell />, { manager, path: '/signed-in' });
      // Signing in and the redirect home can land in separate renders: wait for both.
      await waitFor(() => {
        expect(screen.getByTestId('auth')).toHaveTextContent('signedIn');
        expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/);
      });
    },
  );

  it('reports a failed callback and goes home', async () => {
    window.history.replaceState(null, '', '/signed-in?error=access_denied');
    const manager = fakeManager({ callback: Promise.reject(new Error('denied')) });
    renderWithProviders(<Shell />, { manager, path: '/signed-in' });
    expect(await screen.findByRole('status')).toHaveTextContent('Sign-in did not complete');
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/));
    // Signing in again clears the notice.
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('treats a failed session restore as signed out without leaving the page', async () => {
    const manager = fakeManager();
    vi.mocked(manager.getUser).mockRejectedValue(new Error('storage'));
    renderWithProviders(<Shell />, { manager, path: '/account' });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    expect(screen.getByTestId('where')).toHaveTextContent('/account');
  });

  it('follows user loaded and unloaded events (token renewal, sign-out elsewhere)', async () => {
    const manager = fakeManager();
    renderWithProviders(<Shell />, { manager });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    act(() => manager.emitLoaded(fakeUser()));
    expect(screen.getByTestId('auth')).toHaveTextContent('signedIn');
    act(() => manager.emitUnloaded());
    expect(screen.getByTestId('auth')).toHaveTextContent('signedOut');
  });

  it('signs out after the idle period, and activity postpones it', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const listens = vi.spyOn(window, 'addEventListener');
    const manager = fakeManager({ user: fakeUser() });
    renderWithProviders(
      <AuthProvider manager={manager} idleMs={1000}>
        <Shell />
      </AuthProvider>,
    );
    // The idle timer starts a moment after "signedIn" is on the page, just before the provider
    // listens for activity.
    await waitFor(() => expect(listens.mock.calls.map(([event]) => event)).toContain('keydown'));
    expect(screen.getAllByTestId('auth')[0]).toHaveTextContent('signedIn');
    act(() => vi.advanceTimersByTime(800));
    act(() => window.dispatchEvent(new KeyboardEvent('keydown')));
    act(() => vi.advanceTimersByTime(800));
    expect(manager.signoutRedirect).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(300));
    // The identity provider's session ends, not just this page's copy of the token.
    expect(manager.signoutRedirect).toHaveBeenCalledOnce();
    expect(screen.getAllByTestId('auth')[0]).toHaveTextContent('signedOut');
    expect(screen.getAllByRole('status')[0]).toHaveTextContent('15 minutes without activity');
    expect(window.sessionStorage.getItem(SIGNED_OUT_IDLE)).toBe('1');
  });

  it('forgets the token here when the identity provider cannot be reached at the idle sign-out', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const manager = fakeManager({ user: fakeUser() });
    vi.mocked(manager.signoutRedirect).mockRejectedValue(new Error('offline'));
    renderWithProviders(
      <AuthProvider manager={manager} idleMs={1000}>
        <Shell />
      </AuthProvider>,
    );
    await waitFor(() => expect(screen.getAllByTestId('auth')[0]).toHaveTextContent('signedIn'));
    act(() => vi.advanceTimersByTime(1100));
    await waitFor(() => expect(manager.removeUser).toHaveBeenCalledOnce());
  });

  it('tells whoever comes back from the idle sign-out why they were signed out, once', async () => {
    window.sessionStorage.setItem(SIGNED_OUT_IDLE, '1');
    renderWithProviders(<Shell />, { manager: fakeManager() });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    expect(screen.getAllByRole('status')[0]).toHaveTextContent('15 minutes without activity');
    expect(window.sessionStorage.getItem(SIGNED_OUT_IDLE)).toBeNull();
  });

  it('stops listening to user events when unmounted', async () => {
    const manager = fakeManager();
    const { unmount } = renderWithProviders(<Shell />, { manager });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    expect(manager.subscribed()).toBe(true);
    unmount();
    expect(manager.subscribed()).toBe(false);
  });

  it.each([
    ['result', (r: Settle) => r.resolve(fakeUser())],
    ['failure', (r: Settle) => r.reject(new Error('late'))],
  ])('ignores a stale %s from a replaced manager', async (_, settle) => {
    const first = fakeManager();
    const pending = deferred();
    vi.mocked(first.getUser).mockReturnValue(pending.promise);
    const { rerender } = render(<Harness manager={first} />);
    rerender(<Harness manager={fakeManager()} />);
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    await act(async () => {
      settle(pending);
      await pending.promise.catch(() => undefined);
    });
    expect(screen.getByTestId('auth')).toHaveTextContent('signedOut');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('requires a provider', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    expect(() => render(<Probe />)).toThrow('useAuth must be used inside <AuthProvider>');
  });
});

describe('when the API asks for a second factor', () => {
  function asking() {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 401,
        headers: new Headers({
          'WWW-Authenticate': 'Bearer error="insufficient_user_authentication"',
        }),
        json: () => Promise.resolve({}),
      }),
    );
  }

  afterEach(() => {
    vi.unstubAllGlobals();
    window.sessionStorage.clear();
  });

  it('signs in afresh once, and then signs out and says why', async () => {
    window.history.replaceState(null, '', '/tasks');
    const manager = fakeManager({ user: fakeUser() });
    renderWithProviders(<Shell />, { manager, path: '/tasks' });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedIn'));
    asking();

    await apiGet('/v1/me', {}, 't').catch(() => undefined);
    expect(manager.signinRedirect).toHaveBeenCalledExactlyOnceWith('/tasks', 'login');
    expect(window.sessionStorage.getItem(SECOND_FACTOR_ASKED)).toBe('1');
    expect(screen.getByTestId('auth')).toHaveTextContent('signedIn');

    // Back from that sign-in, and still without one: no second round trip, no loop.
    await act(() => apiGet('/v1/me', {}, 't').catch(() => undefined));
    expect(manager.signinRedirect).toHaveBeenCalledOnce();
    expect(manager.removeUser).toHaveBeenCalledOnce();
    expect(screen.getByTestId('auth')).toHaveTextContent('signedOut');
    expect(screen.getByRole('status')).toHaveTextContent(/a passkey or a code/);
    expect(window.sessionStorage.getItem(SECOND_FACTOR_ASKED)).toBeNull();
  });

  it('asks again after the user signs in or out themselves', async () => {
    window.sessionStorage.setItem(SECOND_FACTOR_ASKED, '1');
    const manager = fakeManager();
    renderWithProviders(<Shell />, { manager });
    await waitFor(() => expect(screen.getByTestId('auth')).toHaveTextContent('signedOut'));
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(window.sessionStorage.getItem(SECOND_FACTOR_ASKED)).toBeNull();
  });

  it('clears the flag on sign-out too, and stops listening when gone', async () => {
    window.sessionStorage.setItem(SECOND_FACTOR_ASKED, '1');
    const manager = fakeManager({ user: fakeUser() });
    const { unmount } = renderWithProviders(<Shell />, { manager });
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    expect(window.sessionStorage.getItem(SECOND_FACTOR_ASKED)).toBeNull();
    unmount();
    asking();
    await apiGet('/v1/me', {}, 't').catch(() => undefined);
    expect(manager.signinRedirect).not.toHaveBeenCalled();
  });
});
