/** The Medicaid programs decided by the SSI method: apply, find it in the list, decide. */
import type { Page } from '@playwright/test';

import { household } from '../lib/households';
import { expectTitle, openAsWorker, questions } from '../lib/snap';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf } from '../lib/words';

const t = wordsOf('en');

const HOMES = {
  msp: household('elderly_couple_medicare'),
  ead: household('elderly_couple_medicare'),
  ltss: household('spouse_in_nursing_facility'),
};
type Kind = keyof typeof HOMES;

const yesNo = (yes: boolean) => `intake.${yes ? 'yes' : 'no'}`;

/** Fills in the form for a couple. Each part of it is a group with a heading of its own. */
async function fillIn(page: Page, kind: Kind) {
  const home = HOMES[kind];
  const part = (title: string) => page.getByRole('group', { name: t(title), exact: true });
  const nameOf = (ref: string) => {
    const { given_name, family_name } = home.people.find((p) => p.person_ref === ref)!;
    return `${given_name} ${family_name}`;
  };

  for (const [i, who] of (['applicant', 'spouse'] as const).entries()) {
    const person = home.people[i]!;
    const q = questions(part(`ssi.apply.${who}.title`), t);
    if (who === 'spouse') {
      const asked = kind === 'ltss' ? 'ltss' : 'ssi';
      await q.answer(`${asked}.apply.fields.has_spouse`, yesNo(true));
      if (kind !== 'ltss') await q.answer('ssi.apply.fields.spouse_applying', yesNo(true));
    }
    await q.type('ssi.apply.fields.people.given_name', person.given_name);
    await q.type('ssi.apply.fields.people.family_name', person.family_name);
    await q.type('ssi.apply.fields.people.birth_date', person.date_of_birth);
    await q.choose(
      'ssi.apply.fields.people.citizenship_status',
      t('intake.citizenship.us_citizen'),
    );
    await q.answer('ssi.apply.fields.people.disabled', yesNo(person.disabled));
    const medicare =
      kind === 'msp'
        ? q
        : who === 'applicant'
          ? questions(part('ltss.apply.medicare.title'), t)
          : null;
    if (kind !== 'ead' && medicare) {
      await medicare.answer('msp.apply.fields.medicare.part_a', 'msp.apply.partA.premium_free');
      await medicare.answer('msp.apply.fields.medicare.part_b', yesNo(true));
    }
    if (kind === 'msp')
      await q.answer('msp.apply.fields.medicare.part_b_immunosuppressive_only', yesNo(false));
  }

  if (kind === 'ltss') {
    const care = questions(part('ltss.apply.care.title'), t);
    await care.answer('ltss.apply.fields.setting', 'ltss.apply.care.settings.nursing_facility');
    await care.answer('ltss.apply.fields.assessed', yesNo(true));
    await care.choose('ltss.apply.fields.level', t('ltss.apply.care.levels.highest'));
    await questions(page, t).type('ltss.apply.fields.medical_expenses', '0');
    await questions(page, t).answer('ltss.apply.fields.share', yesNo(false));
  }
  if (kind === 'msp') await questions(page, t).answer('msp.apply.fields.extra_help', yesNo(false));

  const income = part('ssi.apply.income.title');
  for (const { person_ref, type, amount, frequency } of home.income) {
    await income.getByRole('button', { name: t('intake.add.income'), exact: true }).click();
    const row = questions(income, t, 'last');
    await row.choose('ssi.apply.fields.income.person', nameOf(person_ref!));
    await row.choose('ssi.apply.fields.income.type', t(`intake.incomeTypes.${type}`));
    await row.choose('ssi.apply.fields.income.frequency', t(`intake.frequencies.${frequency}`));
    await row.type('ssi.apply.fields.income.amount', amount);
  }
  const resources = part('ssi.apply.resources.title');
  for (const { owners, type, value } of home.resources) {
    await resources.getByRole('button', { name: t('intake.add.resources'), exact: true }).click();
    const row = questions(resources, t, 'last');
    const owner = owners.length > 1 ? t('ssi.apply.resources.both') : nameOf(owners[0]!);
    await row.choose('ssi.apply.fields.resources.owners', owner);
    await row.choose('ssi.apply.fields.resources.type', t(`intake.resourceTypes.${type}`));
    await row.type('ssi.apply.fields.resources.value', value);
  }
  return nameOf(home.people[0]!.person_ref);
}

for (const kind of Object.keys(HOMES) as Kind[]) {
  test(`${kind.toUpperCase()}: apply, find it in the list and decide`, async ({ page }) => {
    const main = page.getByRole('main');
    await openAsWorker(page, `/${kind}/applications`, 'en');
    await expectTitle(page, t(`${kind}.list.title`));
    await expectAccessible(page);

    await main.getByRole('link', { name: t('ssi.list.apply') }).click();
    await expectTitle(page, t(`${kind}.apply.title`));
    const name = await fillIn(page, kind);
    await expectAccessible(page);
    await page.getByRole('button', { name: t('intake.submit') }).click();
    await expect(page.getByRole('heading', { name: t('intake.submitted.title') })).toBeVisible();
    const link = main.getByRole('link', { name: t('intake.submitted.decide') });
    const path = await link.getAttribute('href');

    await page.getByRole('link', { name: t(`nav.${kind}`), exact: true }).click();
    const row = main.getByRole('row').filter({ has: page.locator(`a[href="${path}"]`) });
    await expect(row).toContainText(name);
    await expect(row).toContainText(t('decide.list.notDecided'));
    await row.getByRole('link').click();

    await expectTitle(page, t(`${kind}.decide.title`));
    await expectAccessible(page);
    await page.getByRole('button', { name: t('decide.submit') }).click();
    await expect(page.getByRole('heading', { name: t('ssi.decide.done.title') })).toBeVisible();
    // The form can't take everything these programs ask yet, such as what a home is worth to them.
    // So the decision says that answers are missing, and grants nobody anything.
    await expect(main).toContainText(t('ssi.decide.done.none'));
    const outcome = t('result.outcome.unknown.title');
    await main
      .getByRole('link', { name: new RegExp(`^${name}, .*: ${outcome}`) })
      .first()
      .click();
    await expectTitle(page, t(`${kind}.result.title`));
    await expect(main).toContainText(t(`${kind}.result.demo`));
    await expectAccessible(page);
  });
}
