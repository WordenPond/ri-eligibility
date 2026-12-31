/** An application filed and decided by keyboard alone, always seeing where the focus is. */
import type { Locator, Page } from '@playwright/test';

import { household } from '../lib/households';
import { expectTitle } from '../lib/snap';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf } from '../lib/words';

const t = wordsOf('en');

/** Whether the element that has the focus is on screen, with an outline or a ring around it. */
const focusShows = (page: Page) =>
  page.evaluate(() => {
    const at = document.activeElement;
    if (!at || at === document.body) return true; // on its way around the page
    const { outlineStyle, outlineWidth, boxShadow } = getComputedStyle(at);
    const { width, height, bottom, right } = at.getBoundingClientRect();
    const ring = (outlineStyle !== 'none' && parseFloat(outlineWidth) > 0) || boxShadow !== 'none';
    return ring && width > 1 && height > 1 && bottom > 0 && right > 0;
  });

/** Presses Tab until the focus is there, and checks at every stop that it can be seen. */
async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let i = 0; i < 80; i++) {
    if (await target.evaluate((element) => element === document.activeElement)) return;
    const before = await page.evaluateHandle(() => document.activeElement);
    await page.keyboard.press('Tab');
    // A date is a field with stops inside it, such as its calendar, which the browser outlines.
    const within = await page.evaluate(
      (was) => was === document.activeElement && was?.getAttribute('type') === 'date',
      before,
    );
    const at = await page.evaluate(() => document.activeElement?.outerHTML.slice(0, 200));
    expect(within || (await focusShows(page)), `focus can be seen on ${at}`).toBe(true);
  }
  throw new Error('the focus never got there');
}

test('Keyboard only: file and decide an application', async ({ page }) => {
  test.slow(); // every stop on the way is a key of its own
  const home = household('single_low_wage_adult');
  const person = home.people[0]!;
  const name = `${person.given_name} ${person.family_name}`;
  const press = async (target: Locator, key = 'Enter') => {
    await tabTo(page, target);
    await page.keyboard.press(key);
  };
  const type = async (label: string, text: string) => {
    await tabTo(page, page.getByLabel(t(label), { exact: true }));
    await page.keyboard.type(text);
  };
  const choose = async (label: string, option: string) => {
    const list = page.getByLabel(t(label), { exact: true });
    await tabTo(page, list);
    const chosen = () => list.evaluate((s: HTMLSelectElement) => s.selectedOptions[0]?.label);
    for (let i = 0; i < 40 && (await chosen()) !== option; i++)
      await page.keyboard.press('ArrowDown');
    expect(await chosen()).toBe(option);
  };
  /** The focus enters at Yes, and the arrow goes on to No. */
  const no = async (label: string) => {
    const asked = page.getByRole('radiogroup', { name: t(label), exact: true });
    await press(asked.getByRole('radio').first(), 'ArrowDown');
    await expect(asked.getByRole('radio', { name: t('intake.no'), exact: true })).toBeChecked();
  };

  await page.goto('/ead/apply');
  await press(page.getByRole('link', { name: t('app.skipToContent') }));
  await press(page.getByRole('main').getByRole('button', { name: t('auth.signIn') }));
  await expect(page.getByRole('link', { name: /worker1/ })).toBeVisible();
  await expectTitle(page, t('ead.apply.title'));

  await type('ssi.apply.fields.people.given_name', person.given_name);
  await type('ssi.apply.fields.people.family_name', person.family_name);
  const [year, month, day] = person.date_of_birth.split('-');
  await type('ssi.apply.fields.people.birth_date', `${month}${day}${year}`);
  await expect(page.getByLabel(t('ssi.apply.fields.people.birth_date'))).toHaveValue(
    person.date_of_birth,
  );
  await choose('ssi.apply.fields.people.citizenship_status', t('intake.citizenship.us_citizen'));
  await no('ssi.apply.fields.people.disabled');
  await no('ssi.apply.fields.has_spouse');
  for (const { type: kind, amount, frequency } of home.income) {
    await press(page.getByRole('button', { name: t('intake.add.income') }));
    await choose('ssi.apply.fields.income.person', name);
    await choose('ssi.apply.fields.income.type', t(`intake.incomeTypes.${kind}`));
    await choose('ssi.apply.fields.income.frequency', t(`intake.frequencies.${frequency}`));
    await type('ssi.apply.fields.income.amount', amount);
  }
  await expectAccessible(page);
  await press(page.getByRole('button', { name: t('intake.submit') }));

  await expect(page.getByRole('heading', { name: t('intake.submitted.title') })).toBeFocused();
  await press(page.getByRole('link', { name: t('intake.submitted.decide') }));
  await expectTitle(page, t('ead.decide.title'));
  await press(page.getByRole('button', { name: t('decide.submit') }));
  await expect(page.getByRole('heading', { name: t('ssi.decide.done.title') })).toBeFocused();

  // Under 65, and neither blind nor disabled: whatever else is open, the answer is no.
  const outcome = t('result.outcome.fail.title');
  const decision = page.getByRole('link', { name: new RegExp(`^${name}, .*: ${outcome}`) });
  await press(decision.first());
  await expectTitle(page, t('ead.result.title'));
  await expect(page.getByRole('main')).toContainText(t('ead.result.outcome.fail', { name }));
  await expectAccessible(page);
});
