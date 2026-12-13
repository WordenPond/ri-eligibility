import { afterEach, beforeEach, expect, vi } from 'vitest';

/** The pages that show people's data must never write to the console, whatever happens. */
export const consoleSpies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((method) => ({
  method,
  spy: vi.spyOn(console, method),
}));

/** Fails every test of the file that writes to the console. */
export function silentConsole() {
  beforeEach(() => {
    for (const { spy } of consoleSpies) spy.mockClear();
  });
  afterEach(() => {
    for (const { method, spy } of consoleSpies) expect(spy, `console.${method}`).not.toBeCalled();
  });
}
