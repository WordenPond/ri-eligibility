/** Signing in and out as each kind of user, and what the menu offers them. */
import { BASE } from '../lib/env';
import { signInAs } from '../lib/signIn';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf } from '../lib/words';

// A trace would keep the password. These tests start signed out.
test.use({ trace: 'off', storageState: { cookies: [], origins: [] } });

const en = wordsOf('en');
const es = wordsOf('es');

/** Each user's role, and the links in the menu that only some are shown. */
const USERS = {
  worker1: { role: 'eligibility_worker', shown: [] },
  supervisor1: { role: 'supervisor', shown: ['supervisor'] },
  auditor1: { role: 'auditor', shown: [] },
  policy1: { role: 'policy_admin', shown: ['plans'] },
  assister1: { role: 'assister', shown: [] },
  admin1: { role: 'account_admin', shown: [] },
  rep1: { role: 'authorized_representative', shown: [] },
  applicant1: { role: 'applicant', shown: [] },
} satisfies Record<string, { role: string; shown: string[] }>;

for (const [user, { role, shown }] of Object.entries(USERS)) {
  test(`${user} signs in and out`, async ({ page }) => {
    await page.goto('/account');
    await page
      .getByRole('banner')
      .getByRole('button', { name: en('auth.signIn') })
      .click();
    await signInAs(page, user);

    await page.waitForURL(`${BASE}/account`);
    const signedIn = page.getByRole('link', { name: en('auth.signedInAs', { name: user }) });
    await expect(signedIn).toBeVisible();
    await expect(
      page.getByRole('main').getByText(en(`roles.${role}`), { exact: true }),
    ).toBeVisible();
    const menu = page.getByRole('navigation', { name: en('nav.label') });
    for (const link of ['supervisor', 'plans'])
      await expect(menu.getByRole('link', { name: en(`nav.${link}`) })).toHaveCount(
        (shown as string[]).includes(link) ? 1 : 0,
      );
    await expectAccessible(page);

    // Nothing about the sign-in stays where another page or a later user could read it.
    const kept = () =>
      page.evaluate(() => [...Object.keys(localStorage), ...Object.keys(sessionStorage)]);
    expect(await kept()).toEqual([]);

    await page.getByRole('combobox', { name: en('app.language'), exact: true }).selectOption('es');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(es('account.title'));
    await expect(
      page.getByRole('main').getByText(es(`roles.${role}`), { exact: true }),
    ).toBeVisible();

    await page.getByRole('button', { name: es('auth.signOut') }).click();
    await page.waitForURL(`${BASE}/`);
    // The provider's session ended too: signing in asks for the password again.
    await page.getByRole('button', { name: en('auth.signIn') }).click();
    await expect(page.locator('#password')).toBeVisible();
  });
}
