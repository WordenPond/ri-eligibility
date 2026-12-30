/** SNAP from the application to the notice, as a worker does it, in each language. */
import type { Locator, Page } from '@playwright/test';

import { household } from '../lib/households';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf, type Language, type Words } from '../lib/words';

/** The questions within a part of the page, found by their labels. */
function questions(within: Page | Locator, t: Words) {
  const field = (key: string) => within.getByLabel(t(key), { exact: true });
  return {
    type: (key: string, value: string) => field(key).fill(value),
    choose: (key: string, option: string) => field(key).selectOption({ label: option }),
    answer: (key: string, option: string) =>
      within
        .getByRole('radiogroup', { name: t(key), exact: true })
        .getByRole('radio', { name: t(option), exact: true })
        .check(),
  };
}

/** The form, with its rows and steps. */
function form(page: Page, t: Words) {
  return {
    ...questions(page, t),
    /** Adds a row, such as an income, and returns its questions. */
    async add(section: string, n: number) {
      await page.getByRole('button', { name: t(`intake.add.${section}`) }).click();
      return questions(page.getByRole('group', { name: t(`intake.rows.${section}`, { n }) }), t);
    },
    /** Checks which step is on screen, then goes to the next one. */
    async next(step: string) {
      const heading = page.getByRole('heading', { level: 2 });
      await expect(heading).toContainText(t(`intake.steps.${step}`));
      await expectAccessible(page);
      await page.getByRole('button', { name: t('intake.next'), exact: true }).click();
    },
  };
}

async function fillIn(page: Page, t: Words) {
  const home = household('single_low_wage_adult');
  const [person] = home.people;
  const name = `${person!.given_name} ${person!.family_name}`;
  const f = form(page, t);

  await f.type('intake.fields.people.given_name', person!.given_name);
  await f.type('intake.fields.people.family_name', person!.family_name);
  await f.type('intake.fields.people.birth_date', person!.date_of_birth);
  await f.choose('intake.fields.people.citizenship_status', t('intake.citizenship.us_citizen'));
  await f.answer('intake.fields.people.disabled', 'intake.no');
  await f.choose('intake.fields.applicant', name);
  await f.next('people');
  await f.next('relationships');
  await f.next('living');

  for (const [i, { type, amount, frequency }] of home.income.entries()) {
    const row = await f.add('income', i + 1);
    await row.choose('intake.fields.income.person', name);
    await row.choose('intake.fields.income.type', t(`intake.incomeTypes.${type}`));
    await row.type('intake.fields.income.amount', amount);
    await row.choose('intake.fields.income.frequency', t(`intake.frequencies.${frequency}`));
  }
  await f.next('income');
  for (const [i, { type, amount, frequency }] of home.expenses.entries()) {
    const row = await f.add('expenses', i + 1);
    await row.choose('intake.fields.expenses.type', t(`intake.expenseTypes.${type}`));
    await row.type('intake.fields.expenses.amount', amount);
    await row.choose('intake.fields.expenses.frequency', t(`intake.frequencies.${frequency}`));
    await row.choose('intake.fields.expenses.paid_by', name);
  }
  await f.next('expenses');
  for (const [i, { type, value }] of home.resources.entries()) {
    const row = await f.add('resources', i + 1);
    await row.choose('intake.fields.resources.type', t(`intake.resourceTypes.${type}`));
    await row.type('intake.fields.resources.value', value);
    await row.choose('intake.fields.resources.owner', name);
  }
  await f.next('resources');

  await f.choose('intake.ask.home', t('record.homes.private_residence'));
  await f.type('record.address.line1', home.address.line1);
  await f.type('record.address.city', home.address.city);
  await f.type('record.address.state', home.address.state);
  await f.type('record.address.zip5', home.address.zip);
  await f.answer('intake.ask.riWorks', 'intake.no');
  await f.answer('record.ask.household.farmworker', 'intake.no');
  await f.next('household');

  await f.choose('intake.ask.ssn', t('intake.ssn.has_number'));
  await f.choose('record.ask.student-status.enrollment', t('record.enrollments.not_enrolled'));
  await f.type('record.ask.work-status.weekly_hours', '20');
  await f.type('record.ask.work-status.unpaid_hours', '0');
  await f.type('record.ask.work-status.program_hours', '0');
  for (const asked of [
    'workfare',
    'unfit',
    'pregnant',
    'cares_for_incapacitated',
    'unemployment_claim',
    'other_exemption',
    'indian',
  ])
    await f.answer(`record.ask.work-status.${asked}`, 'intake.no');
  await f.next('about');
  return name;
}

for (const language of ['en', 'es'] satisfies Language[]) {
  test(`SNAP: apply, decide and read the notice (${language})`, async ({ page }) => {
    const t = wordsOf(language);
    const main = page.getByRole('main');
    const title = (key: string) =>
      expect(page.getByRole('heading', { level: 1 })).toHaveText(t(key));

    // The provider remembers worker1 (session.setup.ts), so signing in asks for nothing.
    await page.goto('/snap/apply');
    await page.getByRole('banner').getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByRole('link', { name: /worker1/ })).toBeVisible();
    await page.getByRole('combobox', { name: 'Language', exact: true }).selectOption(language);
    await page.getByRole('link', { name: t('nav.apply'), exact: true }).click();
    await title('intake.title');

    const name = await fillIn(page, t);
    await expect(page.getByRole('heading', { level: 2 })).toContainText(t('intake.steps.review'));
    await expect(main).toContainText(name);
    await expectAccessible(page);
    await page.getByRole('button', { name: t('intake.submit') }).click();
    await expect(page.getByRole('heading', { name: t('intake.submitted.title') })).toBeVisible();

    await page.getByRole('link', { name: t('intake.submitted.decide') }).click();
    await title('decide.title');
    await expect(main).toContainText(name);
    await expectAccessible(page);
    await page.getByRole('button', { name: t('decide.submit') }).click();

    // What no form can hold is still to come: the check of the disqualification records, the number
    // itself, which a worker records later, and the interview (7 CFR 273.2(e), (f)(1)(v)).
    await title('result.title');
    await expect(
      page.getByRole('heading', { name: t('result.outcome.unknown.title') }),
    ).toBeVisible();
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
    await title('notice.title');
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
