import { act, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  document.body.innerHTML = '';
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe('main entry point', () => {
  // Order matters: main.tsx mounts a React root that Testing Library cannot unmount, so the
  // mounting test runs last to avoid a live tree reacting to the next test's module reset.
  it('fails loudly when the #root element is missing', async () => {
    document.body.innerHTML = '';
    await expect(import('./main')).rejects.toThrow('Root element #root not found');
  });

  it('mounts the app into #root and renders the status page', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ status: 'ok' }),
      }),
    );
    document.body.innerHTML = '<div id="root"></div>';
    // main.tsx mounts React itself (outside Testing Library), so wrap the import in act().
    // Flush the i18n init and the health fetch inside act() as well.
    await act(async () => {
      await import('./main');
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(
      await screen.findByRole('heading', { level: 1, name: 'System status' }),
    ).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(document.getElementById('root')?.childElementCount).toBe(1);
  });
});
