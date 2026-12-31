/** What a SNAP decision still needs, recorded after filing: first the answers, then the proof. */
import { apply, decide, expectTitle, questions } from '../lib/snap';
import { expect, expectAccessible, test } from '../lib/test';
import { wordsOf } from '../lib/words';

test('SNAP: record answers and proof after filing, and decide again', async ({ page }) => {
  test.slow(); // it files an application first, then decides three times
  const t = wordsOf('en');
  const main = page.getByRole('main');
  const q = questions(page, t);

  /** Follows the decision's first open fact to the page where answers and proof are recorded. */
  async function openAnswers(list: 'needed' | 'verify') {
    await main.locator(`a[href*="/answers/${list}-"]`).first().click();
    await expectTitle(page, t('record.title'));
  }
  /** Fills in the form that is open, and checks that it was recorded. */
  async function send(fill: () => Promise<unknown>) {
    await fill();
    await expectAccessible(page);
    await main.locator('form button[type=submit]').click();
    await expect(page.getByRole('status').getByText(t('record.done.saved'))).toBeVisible();
  }
  /** Opens the form of a fact in the list of open ones. */
  const open = (action: string, fact: string) =>
    main
      .getByRole('button', {
        name: `${t(`record.actions.${action}`)} : ${t(`explain.facts.${fact}`)}`,
        exact: true,
      })
      .first()
      .click();
  async function decideAgain(outcome: string) {
    await page.getByRole('status').getByRole('link').click();
    await expectTitle(page, t('decide.title'));
    await decide(page, t, outcome);
    await expect(main).toContainText(t('demo.label'));
  }

  await apply(page, 'en', t);
  await decide(page, t, 'unknown');

  // The first one that is missing leads straight to its form.
  await openAnswers('needed');
  await send(async () => {
    await q.answer('record.ask.disqualifications.disqualifications', 'record.several.matches.none');
    await q.choose('record.about.checkedWith', t('record.sources.caseworker'));
  });
  // Someone who has applied for a number can get SNAP meanwhile (7 CFR 273.6(b)).
  await open('record', 'ssn');
  await send(async () => {
    await q.answer('record.ask.ssn.number', 'intake.no');
    await q.choose('record.ask.ssn.status', t('record.ssnStatus.applied'));
    await q.answer('record.about.proof', 'intake.yes');
    await q.choose('record.about.source', t('record.sources.document'));
  });
  await open('record', 'interview');
  await send(async () => {
    const today = new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
    await q.choose('record.ask.interview.outcome', t('record.interviewOutcomes.held'));
    await q.type('record.ask.interview.on', today);
    await q.choose('record.ask.interview.method', t('record.interviewMethods.telephone'));
  });

  // Every answer is there, but the wages and the rent still wait for proof.
  await decideAgain('pending_verification');
  await openAnswers('verify');
  for (const fact of ['income', 'expense']) {
    await open('verify', fact);
    await send(() => q.choose('record.about.verify.source', t('record.sources.document')));
  }
  await decideAgain('pass');
  await expect(main.locator('a[href*="/answers/"]')).toHaveCount(0);
  await expect(main).toContainText(t('result.notChecked.text'));
  await expectAccessible(page);
});
