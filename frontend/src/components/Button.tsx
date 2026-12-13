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
  const look = primary ? 'bg-blue-800 text-white' : 'border border-slate-500 bg-white';
  return (
    <button
      id={id}
      type={type}
      className={`rounded px-4 py-2 aria-disabled:opacity-60 ${look}`}
      aria-disabled={busy || undefined}
      onClick={busy ? undefined : onClick}
    >
      {children}
    </button>
  );
}
