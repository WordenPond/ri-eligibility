/** A supervisor asks for a report, and the `reports` worker counts it (#399):
 * docs/architecture/reports.md. Totals only: nothing about anyone is on the page. */
import { signInAs } from '../lib/signIn';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf } from '../lib/words';

// A trace would keep the password: this test signs supervisor1 in.
test.use({ trace: 'off', storageState: { cookies: [], origins: [] } });

const t = wordsOf('en');
/** The start of a sentence of ours, before what it says of the moment. */
const before = (key: string) => t(key, { at: '\u0000' }).split('\u0000')[0] as string;

test('a supervisor asks for the FNS-366B and the worker counts it', async ({ page }) => {
  await page.goto('/reports/fns-366b');
  await page
    .getByRole('banner')
    .getByRole('button', { name: t('auth.signIn') })
    .click();
  await signInAs(page, 'supervisor1');

  const main = page.getByRole('main');
  const counted = main.getByText(before('reports.countedAt'));
  // The other browser, or an earlier run, may have counted this quarter already.
  const ask = main.getByRole('button', {
    name: new RegExp(`^(${t('reports.count')}|${t('reports.countAgain')})$`),
  });
  await expect(ask).toBeVisible();
  await ask.click();

  // Being counted, then counted: the page looks again by itself.
  const preparing = main.getByRole('status').filter({
    hasText: new RegExp(`^(${t('reports.preparing')}|${t('reports.preparingNewer')})$`),
  });
  await expect(preparing).toBeVisible();
  await expect(preparing).toBeHidden({ timeout: 120_000 });
  await expect(counted).toBeVisible();
  await expect(main.getByRole('rowheader').first()).toBeVisible();
  await expectAccessible(page);
});
