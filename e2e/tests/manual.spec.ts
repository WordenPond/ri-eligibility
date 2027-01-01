/** The policy manual, which anyone can read without signing in. */
import { expect, expectAccessible, test } from '../lib/test';

test('Policy manual: figures and rules, with the independence notice', async ({ page }) => {
  await page.goto('/manual/');
  for (const section of [null, 'Figures', 'Rules']) {
    if (section) await page.getByRole('link', { name: section, exact: true }).first().click();
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(section ?? 'Policy manual');
    await expect(page.locator('body')).toContainText(
      'It is independent and is not an official publication of the State of Rhode Island, CMS or FNS.',
    );
    await expectAccessible(page);
  }
});
