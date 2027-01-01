/** Signs worker1 in once, so that the journeys don't type a password and can keep a trace. */
import { WORKER_SESSION } from '../lib/env';
import { signInAs } from '../lib/signIn';
import { expect, test } from '../lib/test';
import { wordsOf } from '../lib/words';

test.use({ trace: 'off' });
const t = wordsOf('en');

test('worker1 signs in for the journeys', async ({ page }) => {
  await page.goto('/account');
  await page
    .getByRole('banner')
    .getByRole('button', { name: t('auth.signIn') })
    .click();
  await signInAs(page, 'worker1');
  await expect(
    page.getByRole('link', { name: t('auth.signedInAs', { name: 'worker1' }) }),
  ).toBeVisible();
  // The provider's session only: the app keeps its own tokens in memory.
  await page.context().storageState({ path: WORKER_SESSION });
});
