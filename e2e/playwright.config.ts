/** Browser tests of the whole system: docs/architecture/end-to-end-tests.md. */
import { defineConfig, devices } from '@playwright/test';

import { BASE, WORKER_SESSION } from './lib/env';

export default defineConfig({
  testDir: 'tests',
  // Every run files its own applications, so tests never share a record and can run together.
  fullyParallel: true,
  // Two at once slow each other down on a laptop: Firefox then needs more than the time limit.
  workers: Number(process.env.E2E_WORKERS ?? 1),
  // A test that passes only sometimes is broken: it is not tried again.
  retries: 0,
  forbidOnly: true,
  timeout: 240_000, // a code can take 30 seconds to be good again, and a laptop is slow
  expect: { timeout: 15_000 },
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: BASE,
    // The day is the day in Rhode Island, wherever the tests run.
    timezoneId: 'America/New_York',
    video: 'on',
    screenshot: 'on',
    // Everything typed is in a trace, so the tests that type a password turn it off.
    // Without its own pictures: the video has them, and they made Firefox twice as slow.
    trace: { mode: 'on', screenshots: false },
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [
    { name: 'session', testMatch: 'session.setup.ts' },
    ...(['Chrome', 'Firefox'] as const).map((browser) => ({
      name: browser === 'Chrome' ? 'chromium' : 'firefox',
      testMatch: '*.spec.ts',
      dependencies: ['session'],
      use: { ...devices[`Desktop ${browser}`], storageState: WORKER_SESSION },
    })),
  ],
});
