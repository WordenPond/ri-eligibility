import { expect, type Page } from '@playwright/test';

import { otpSecret, password } from './env';
import { code, step } from './totp';

const AT_PROVIDER = /\/realms\/ri-eligibility\//;

/**
 * Types a user's password and authenticator code on the identity provider's pages. Only for tests
 * with `trace: 'off'`: a trace keeps what is typed.
 *
 * A code is good once. When this user's was just used, by the other browser or the smoke checks,
 * the form comes back, and the next code is waited for.
 */
export async function signInAs(page: Page, user: string): Promise<void> {
  await page.waitForURL(AT_PROVIDER);
  await expect(page.locator('#password')).toHaveAttribute('type', 'password'); // dots on video
  await page.locator('#username').fill(user);
  // Not fill(): its step is titled with what was typed, and the report prints the title.
  await page
    .locator('#password')
    .evaluate((field: HTMLInputElement, value) => (field.value = value), password());
  await page.locator('#kc-login').click();

  let used = -1;
  for (let attempt = 0; attempt < 5; attempt++) {
    await expect(page.locator('#otp')).toBeVisible();
    while (step() === used) await page.waitForTimeout(500);
    used = step();
    await page.locator('#otp').fill(code(otpSecret(), used));
    const answered = page.waitForResponse((r) => r.request().method() === 'POST');
    await page.locator('#kc-login').click();
    // Accepted, it sends the browser back to the app. Refused, it shows the form again.
    if ((await answered).status() === 302) {
      await page.waitForURL((url) => !AT_PROVIDER.test(url.href));
      return;
    }
  }
  throw new Error(`the authenticator code of ${user} was refused five times`);
}
