/** SNAP from the application to the notice, as a worker does it, in each language. */
import { apply, decide, expectTitle } from '../lib/snap';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf, type Language } from '../lib/words';

for (const language of ['en', 'es'] satisfies Language[]) {
  test(`SNAP: apply, decide and read the notice (${language})`, async ({ page }) => {
    test.slow(); // it files, decides and gives the notice, which a busy machine takes over 4 minutes for
    const t = wordsOf(language);
    const main = page.getByRole('main');
    const name = await apply(page, language, t);
    await expect(main).toContainText(name);
    await expectAccessible(page);

    // What no form can hold is still to come: the check of the disqualification records, the number
    // itself, which a worker records later, and the interview (7 CFR 273.2(e), (f)(1)(v)).
    await decide(page, t, 'unknown');
    await expect(main.locator('a[href*="/answers/needed-"]')).toHaveText(
      ['disqualifications', 'ssn', 'interview'].map((fact) => t(`explain.facts.${fact}`)),
    );
    // Rent and utilities come to more than a month's income and the money at hand, so SNAP is due
    // within days (7 CFR 273.2(i)(1)(iii)).
    const [expedited] = t('result.about.dueBy', { date: '|' }).split('|');
    await expect(main).toContainText(expedited!);
    await expect(main).toContainText(t('demo.label'));
    await expectAccessible(page);

    await page.getByRole('link', { name: t('result.next.notice') }).click();
    await expectTitle(page, t('notice.title'));
    const notice = page.getByRole('article');
    await expect(notice).toHaveAttribute('lang', language);
    await expect(notice).toContainText(name);
    await expect(notice).toContainText(t('demo.label'));
    await expectAccessible(page);

    const given = page
      .getByRole('region')
      .filter({ hasText: t('notice.given.title') })
      .last();
    await expect(given).toContainText(t('notice.given.none'));
    await page.getByRole('button', { name: t('notice.given.record') }).click();
    await expect(given).not.toContainText(t('notice.given.none'));
  });
}
