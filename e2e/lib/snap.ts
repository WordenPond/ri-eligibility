/** The SNAP application form, filled in as a worker does it for a generated household. */
import type { Locator, Page } from '@playwright/test';

import { household } from './households';
import { expect, expectAccessible } from './test';
import type { Language, Words } from './words';

/** The questions within a part of the page, found by their labels. `last` takes those of the last
 * row, where rows ask the same and have no name of their own. */
export function questions(within: Page | Locator, t: Words, last?: 'last') {
  const field = (key: string) => {
    const found = within.getByLabel(t(key), { exact: true });
    return last ? found.last() : found;
  };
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

/** Checks the title of the page that is open. */
export const expectTitle = (page: Page, title: string) =>
  expect(page.getByRole('heading', { level: 1 })).toHaveText(title);

/** Opens a page as worker1, in a language. The provider remembers them (session.setup.ts), so
 * signing in asks for nothing. */
export async function openAsWorker(page: Page, path: string, language: Language): Promise<void> {
  await page.goto(path);
  await page.getByRole('banner').getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('link', { name: /worker1/ })).toBeVisible();
  await page.getByRole('combobox', { name: 'Language', exact: true }).selectOption(language);
}

/** Signs in, files an application, and goes on to the page that decides it. Returns who applied. */
export async function apply(page: Page, language: Language, t: Words): Promise<string> {
  await openAsWorker(page, '/snap/apply', language);
  await page.getByRole('link', { name: t('nav.apply'), exact: true }).click();
  await expectTitle(page, t('intake.title'));

  const name = await fillIn(page, t);
  await expect(page.getByRole('heading', { level: 2 })).toContainText(t('intake.steps.review'));
  await expect(page.getByRole('main')).toContainText(name);
  await expectAccessible(page);
  await page.getByRole('button', { name: t('intake.submit') }).click();
  await expect(page.getByRole('heading', { name: t('intake.submitted.title') })).toBeVisible();
  await page.getByRole('link', { name: t('intake.submitted.decide') }).click();
  await expectTitle(page, t('decide.title'));
  return name;
}

/** Decides the application that is open, and checks the outcome. */
export async function decide(page: Page, t: Words, outcome: string): Promise<void> {
  await page.getByRole('button', { name: t('decide.submit') }).click();
  await expectTitle(page, t('result.title'));
  const heading = page.getByRole('heading', { name: t(`result.outcome.${outcome}.title`) });
  await expect(heading).toBeVisible();
}
