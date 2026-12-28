import type { ReactNode } from 'react';

export function Button({
  children,
  onClick,
  primary = false,
  type = 'button',
  id,
  busy = false,
}: {
  children: ReactNode;
  onClick?: () => void;
  primary?: boolean;
  type?: 'button' | 'submit';
  id?: string;
  /** Announced as unavailable but still focusable, so focus isn't lost while submitting. */
  busy?: boolean;
}) {
  const look = primary
    ? 'bg-rigov-navy-800 text-white hover:not-aria-disabled:bg-rigov-navy-900'
    : 'border border-rigov-navy-800 bg-white text-rigov-navy-800';
  return (
    <button
      id={id}
      type={type}
      className={`rounded px-4 py-2 aria-disabled:opacity-60 ${look}`}
      aria-disabled={busy || undefined}
      // While busy a press does nothing at all: a submit button would otherwise still submit its
      // form, and send the request a second time.
      onClick={busy ? (event) => event.preventDefault() : onClick}
    >
      {children}
    </button>
  );
}
