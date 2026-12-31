import { act, cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Determination } from '../lib/determinations';
import {
  ANA,
  APPLICATION,
  APPROVED,
  CHOICE,
  DECISION_ID,
  DEMO,
  DENIED,
  IDENTITY_OPEN,
  LEFT_OUT,
  SOONER,
  MATCHED,
  PENDING,
  UNKNOWN,
} from '../test/decisions';
import { fakeManager } from '../test/fakeAuth';
import {
  APPLICATION_ID,
  ASSISTER,
  BEFORE_SIGN_IN,
  renderApp,
  respond,
  stubApi,
  WORKER,
} from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/determinations/${DECISION_ID}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const stub = (determination: Determination, demo = false, given: unknown[] = []) =>
  stubApi({
    demo,
    permissions: WORKER,
    get: {
      [`/v1${PATH}`]: () => respond(200, determination),
      [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
      [`/v1${PATH}/notice/given`]: () => respond(200, given),
    },
  });

async function show(determination: Determination, demo = false) {
  stub(determination, demo);
  const rendered = renderApp(PATH);
  await screen.findByRole('heading', { level: 2, name: /^(How it was decided|Cómo se decidió)$/ });
  return rendered;
}

/** The text of the part of the page under this heading. */
const under = (name: string) =>
  screen.getByRole('heading', { level: 2, name }).parentElement as HTMLElement;
const step = (name: string | RegExp) =>
  screen.getByText(name, { selector: 'summary, summary *' }).closest('details') as HTMLElement;

describe('the result', () => {
  it('shows an approval with its benefits and dates', async () => {
    const { container } = await show(APPROVED);
    expect(under('Eligible')).toHaveTextContent('can get SNAP under the rules checked here');
    const benefits = under('Benefits');
    for (const text of [
      'Each month$668',
      'For November 2026$601',
      'Certification periodNovember 1, 2026 to October 31, 2027',
      'Month of the Interim ReportApril 2027',
      'Has to report monthly income over$3,575',
    ])
      expect(benefits).toHaveTextContent(text);
    expect(benefits).not.toHaveTextContent('These amounts and dates');
    expect(under('People on the application')).toHaveTextContent('Ana Prueba: takes part.');
    const about = under('About this decision');
    expect(about).toHaveTextContent('Expedited serviceNo');
    expect(about).toHaveTextContent('Net monthly income, after deductions$1,182.50');
    expect(about).toHaveTextContent('Date of applicationNovember 4, 2026');
    expect(about).toHaveTextContent(/Decided onDecember 13, 2026\b.* 10:18\sAM/);
    expect(about).toHaveTextContent(DECISION_ID);
    expect(under('What these rules do not check')).toHaveTextContent('State residency, identity');
    for (const absent of ['Why', 'What is missing', 'What has to be verified'])
      expect(screen.queryByRole('heading', { name: absent })).not.toBeInTheDocument();
    expect(screen.queryByText(/thick line/)).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says the notice has not been recorded as given yet', async () => {
    await show(APPROVED);
    expect(under('Next')).toHaveTextContent('Given to the household: Not yet recorded as given.');
  });

  it('lists each time the notice was given to the household', async () => {
    stub(APPROVED, false, [
      {
        id: 'g1',
        determination_id: DECISION_ID,
        language: 'en',
        wording_version: 1,
        kind: 'approval',
        method: 'by_mail',
        given_on: '2026-12-13',
        recorded_at: '2026-12-13T15:18:00Z',
        recorded_by: 'worker-0001',
      },
    ]);
    renderApp(PATH);
    await screen.findByRole('heading', { level: 2, name: 'How it was decided' });
    expect(under('Next')).toHaveTextContent('By mail — December 13, 2026 (English)');
  });

  it('still shows the decision when the record of notices given cannot be loaded', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPROVED),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/notice/given`]: () => respond(500, {}),
      },
    });
    renderApp(PATH);
    await screen.findByRole('heading', { level: 2, name: 'How it was decided' });
    expect(under('Next')).toHaveTextContent('Given to the household: Not yet recorded as given.');
  });

  it('shows a denial with its reasons, and nobody as taking part', async () => {
    const { container } = await show(DENIED);
    expect(under('Not eligible')).toHaveTextContent('The household cannot get SNAP now.');
    expect(under('Why')).toHaveTextContent(
      'Monthly income before deductions is over the limit ($9,000 > $2,345) [SNAP-GROSS-OVER]',
    );
    const people = under('People on the application');
    expect(people).toHaveTextContent('Ana Prueba: counted as a member of the household.');
    expect(people).toHaveTextContent(
      /Luis Prueba: cannot take part\. All of .* count\.Disqualified for an intentional program/,
    );
    expect(people).not.toHaveTextContent('takes part');
    expect(screen.queryByRole('heading', { name: /Benefits/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/State residency/)).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('lists the answers that are missing, by person, and offers the notice of what is missing', async () => {
    const { container } = await show(UNKNOWN);
    const missing = under('What is missing');
    expect(missing).toHaveTextContent('Nobody has answered these questions.');
    const [ana, household] = missing.querySelectorAll(':scope > ul > li');
    expect(ana).toHaveTextContent(
      /^Ana PruebaThe result of checking .* recordsA Social Security number/,
    );
    expect(household).toHaveTextContent(/^The householdWhether anyone does migrant/);
    expect(screen.queryByRole('heading', { name: 'People on the application' })).toBeNull();
    // An application that is not decided yet has a notice of what is missing (#159).
    expect(screen.getByRole('link', { name: 'Read the notice to the household' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Decide this application again' })).toHaveAttribute(
      'href',
      `/snap/applications/${APPLICATION_ID}`,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows what it would bring to include someone, so that the household can choose', async () => {
    const { container } = await show(CHOICE);
    expect(under('What is missing')).toHaveTextContent(
      'Luis PruebaWhether the household wants to include a foster child or a boarder',
    );
    const choices = under('What the household can choose');
    expect(choices).toHaveTextContent('Nobody has asked it yet.');
    const [labels, results] = ['dt', 'dd'].map((tag) =>
      [...choices.querySelectorAll(tag)].map((e) => e.textContent),
    );
    expect(labels).toEqual([
      'Including nobody else',
      'Including Luis Prueba',
      'Including Ana Prueba',
      'Including Ana Prueba, Luis Prueba',
      'Including Luis Prueba, Ana Prueba',
    ]);
    expect(results).toEqual([
      'No benefit, with what is on record now',
      '$195 a month',
      'More has to be answered first',
      '$387 a month, once everything is verified',
      'Something has to be verified first',
    ]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows provisional benefits as what they are, with what has to be verified', async () => {
    const { container } = await show(PENDING);
    expect(under('Not decided: proof is missing')).toHaveTextContent('Nobody is eligible yet.');
    expect(under('What has to be verified')).toHaveTextContent(
      'Ana PruebaA bill (Child support paid; $150; Every month)',
    );
    const benefits = under('Benefits, not final');
    expect(benefits).toHaveTextContent('count what was reported, as if it was verified');
    expect(benefits).toHaveTextContent('Each month$713');
    expect(benefits).toHaveTextContent('Each month, without what is not verified$668');
    expect(under('People on the application')).toHaveTextContent('Ana Prueba: counted as a member');
    // An application that is not decided yet has a notice of what is missing (#159).
    expect(screen.getByRole('link', { name: 'Read the notice to the household' })).toBeTruthy();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says what an approval left out, and until when someone can take part', async () => {
    await show(LEFT_OUT);
    expect(under('Left out, because it is not verified')).toHaveTextContent('Child support paid');
    const benefits = under('Benefits');
    expect(benefits).toHaveTextContent('Each month, if what was left out is verified$713');
    expect(benefits).not.toHaveTextContent('These amounts and dates');
    expect(benefits).toHaveTextContent('$601, paid together with the next month');
    expect(screen.getByText(/Only until December 31, 2026/)).toBeInTheDocument();
    expect(screen.getByText('Yes, with benefits available by November 11, 2026')).toBeVisible();
    // Missing answers of an approval are only about expedited service.
    expect(under('What is missing')).toHaveTextContent('The decision does not depend on these');
  });

  it('names what it did not count because it makes no difference', async () => {
    const { container } = await show({
      ...PENDING,
      outcome: 'fail',
      values: {},
      facts_to_verify: [],
      facts_without_effect: PENDING.facts_to_verify,
    });
    const section = under('Not counted, because it makes no difference');
    expect(section).toHaveTextContent('With proof it would be the same.');
    expect(section).toHaveTextContent('A bill (Child support paid; $150; Every month)');
    expect(within(section).queryByRole('link')).toBeNull(); // the decision doesn't ask for it
    expect(await axeViolations(container)).toEqual([]);
  });

  it("says why the month of application is not paid after the household's delay", async () => {
    const values = {
      ...APPROVED.values,
      initial_month_allotment: '0',
      certification_start: '2026-12-01',
      certification_end: '2027-11-30',
    };
    await show({ ...APPROVED, values });
    const benefits = under('Benefits');
    expect(benefits).toHaveTextContent(
      'For November 2026Not paid: what the household was asked for in writing had not come by day 30',
    );
    expect(benefits).toHaveTextContent('Certification periodDecember 1, 2026 to November 30, 2027');
  });

  it('says that benefits came before the proof, for how long, and what can come later', async () => {
    const { container } = await show(SOONER);
    const sooner = under('Benefits before everything is verified');
    expect(sooner).toHaveTextContent('goes by what was reported, for a short time');
    expect(sooner).toHaveTextContent('has to be verified by December 4, 2026');
    expect(sooner).toHaveTextContent('nothing is paid for the time after November 30, 2026');
    expect(under('What is missing')).toHaveTextContent('can still give these after it gets its');
    const later = under('What can still be verified later');
    expect(later).toHaveTextContent('Child support paid');
    expect(screen.queryByRole('heading', { name: /^Left out/ })).not.toBeInTheDocument();
    expect(under('Benefits')).not.toHaveTextContent('Month of the Interim Report');
    expect(under('Benefits')).toHaveTextContent('For a whole month$668');
    expect(under('Benefits')).not.toHaveTextContent('Each month');
    expect(container).toHaveTextContent('Counted before it is verified');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says that proof of who the applicant is would bring benefits sooner', async () => {
    await show(IDENTITY_OPEN);
    const sooner = under('Benefits before everything is verified');
    expect(sooner).toHaveTextContent('Once the identity of the applicant is verified, decide');
    expect(sooner).not.toHaveTextContent('has to be verified by');
    expect(under('What is missing')).toHaveTextContent('Proof of who they are');
  });

  const NOT_COUNTED =
    'A disqualification that is not verified is not counted. Once it is verified, the decision can ' +
    'be different.';

  it('counts nobody out over a disqualification that still has to be verified', async () => {
    const { container } = await show(MATCHED);
    expect(under('What has to be verified')).toHaveTextContent(
      'Luis PruebaThe result of checking the disqualification records ' +
        '(A disqualification for an intentional program violation)',
    );
    expect(under('Benefits, not final')).toHaveTextContent(`${NOT_COUNTED}Each month$668`);
    expect(under('People on the application')).toHaveTextContent('Luis Prueba: counted as a');
    expect(screen.getByText('Disqualifications on record').closest('li')).toHaveTextContent(
      'Waiting for proof: Disqualifications on record. The result waits for this',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says so of an approval that was decided without it', async () => {
    await show({ ...MATCHED, outcome: 'pass', values: APPROVED.values });
    const left = under('Left out, because it is not verified');
    expect(left).toHaveTextContent('A disqualification for an intentional program violation');
    expect(under('Benefits')).toHaveTextContent(`Benefits${NOT_COUNTED}Each month$668`);
  });

  it('does not rule out benefits while a disqualification could bring them', async () => {
    await show({ ...MATCHED, values: {} });
    const benefits = under('Benefits, not final');
    expect(benefits).toHaveTextContent('As it stands, the household gets no benefits. That could');
    expect(benefits).not.toHaveTextContent('If everything is verified as it was reported');
  });

  it('says who is not in the household, and who takes part only through their income', async () => {
    const roles = { [ANA]: 'excluded_prorate' } as const;
    await show({ ...APPROVED, values: { ...APPROVED.values, member_roles: roles } });
    const people = under('People on the application');
    expect(people).toHaveTextContent('Ana Prueba: cannot take part. Part of their income');
    expect(people).toHaveTextContent('Luis Prueba: not in this SNAP household.');
  });

  // Which amounts there are depends on what is open, and on whether unverified facts were left out.
  const ALL =
    'These amounts and dates count what was reported, as if it was verified. ' +
    'They turn nobody down over an answer when another source has different information.';
  const LESS =
    'These amounts and dates leave out the bills, disabilities and people that are not verified. ' +
    'They count the rest, such as income, as if it was verified.';
  it.each<[string, Determination, Determination['values'], string]>([
    [
      'an answer is missing, and facts were left out',
      UNKNOWN,
      { monthly_allotment_if_verified: '713' },
      `${ALL}Each month$713`,
    ],
    [
      'an answer is missing that only the unverified facts need',
      UNKNOWN,
      { monthly_allotment_without_unverified: '668' },
      'Each month, without what is not verified$668',
    ],
    [
      'facts were left out, and income still has to be verified',
      PENDING,
      { monthly_allotment: '668', monthly_allotment_if_verified: '713' },
      `${LESS}Each month$668Each month, if what was left out is verified$713`,
    ],
    [
      'facts were left out, and the household would get nothing without them',
      PENDING,
      { monthly_allotment_if_verified: '713' },
      `${ALL}Each month$713`,
    ],
    [
      'the household would get nothing, even with all of it verified',
      PENDING,
      {},
      'If everything is verified as it was reported, the household gets no benefits.',
    ],
  ])('says what the amounts count when %s', async (_, determination, values, shown) => {
    await show({ ...determination, values });
    const section = under('Benefits, not final');
    expect(section.textContent).toBe(`Benefits, not final${shown}`);
  });

  it('is fully in Spanish when Spanish is chosen', async () => {
    await i18n.changeLanguage('es');
    const { container } = await show(DENIED);
    expect(under('No cumple los requisitos')).toHaveTextContent('no puede recibir SNAP por ahora');
    expect(under('Por qué')).toHaveTextContent(
      'El ingreso mensual antes de las deducciones pasa del límite ($9,000 > $2,345)',
    );
    expect(under('Sobre esta decisión')).toHaveTextContent('4 de noviembre de 2026');
    expect(step(/Límites de ingreso y recursos/)).toHaveTextContent('Límite de ingreso bruto');
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('a hearing can be requested', () => {
  const WITH_HEARING_RECORD = [...WORKER, 'hearing:record'];
  const HEARINGS = `/v1/hearings?application_id=${APPLICATION_ID}`;

  it('is not shown without hearing:record', async () => {
    stubApi({
      demo: false,
      permissions: WORKER,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPROVED),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/notice/given`]: () => respond(200, []),
      },
    });
    renderApp(PATH);
    await screen.findByText('Eligible');
    expect(screen.queryByText('Ask for a fair hearing')).not.toBeInTheDocument();
  });

  it('records a request, and leads to it', async () => {
    let asked: unknown[] = [];
    const { posts } = stubApi({
      demo: false,
      permissions: WITH_HEARING_RECORD,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPROVED),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/notice/given`]: () => respond(200, []),
        [HEARINGS]: () => respond(200, asked),
      },
      post: () => {
        asked = [
          { id: 'h1', determination_id: DECISION_ID, requested_on: '2026-11-20' },
          { id: 'h2', determination_id: 'another-decision', requested_on: '2026-11-21' },
        ];
        return respond(201, { id: 'h1' });
      },
    });
    renderApp(PATH);
    await screen.findByText('Eligible');
    // The day they asked decides whether benefits go on, so it is never filled in for the worker.
    await userEvent.click(screen.getByRole('button', { name: 'Record the request' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Give the day they asked.');
    expect(posts()).toEqual([]);
    await userEvent.type(screen.getByLabelText('The day they asked'), '2026-11-20');
    await userEvent.type(screen.getByLabelText('Why (optional)'), 'disagree with the amount');
    await userEvent.click(screen.getByRole('button', { name: 'Record the request' }));
    expect(await screen.findByText('The hearing request was recorded.')).toBeInTheDocument();
    // Only the hearings on this decision, each with its page.
    const link = await screen.findByRole('link', { name: 'Asked for on November 20, 2026' });
    expect(link).toHaveAttribute('href', '/hearings/h1');
    expect(screen.queryByText('Asked for on November 21, 2026')).not.toBeInTheDocument();
    const [request] = posts();
    expect(request?.body).toMatchObject({
      determination_id: DECISION_ID,
      requested_on: '2026-11-20',
      channel: 'phone',
      continued_benefits_elected: true,
      expedited: false,
      reason: 'disagree with the amount',
    });
    expect(request?.body).not.toHaveProperty('person_id');
  });

  it('records another member of the household who asked, and that benefits are not to go on', async () => {
    const { posts } = stubApi({
      demo: false,
      permissions: WITH_HEARING_RECORD,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPROVED),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/notice/given`]: () => respond(200, []),
        [HEARINGS]: () => respond(200, []),
      },
      post: () => respond(201, { id: 'h1' }),
    });
    const { container } = renderApp(PATH);
    await screen.findByText('Eligible');
    const other = APPLICATION.people[1] as (typeof APPLICATION.people)[number];
    await userEvent.selectOptions(screen.getByLabelText('Who asked'), other.person_id);
    await userEvent.type(screen.getByLabelText('The day they asked'), '2026-11-20');
    await userEvent.selectOptions(screen.getByLabelText('How the household asked'), 'by_mail');
    await userEvent.click(
      within(screen.getByRole('radiogroup', { name: /^Keep the benefits going/ })).getByLabelText(
        'No',
      ),
    );
    // Only Medicaid has a shorter limit for one that is expedited.
    expect(screen.queryByLabelText(/^Expedited/)).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Record the request' }));
    expect(await screen.findByText('The hearing request was recorded.')).toBeInTheDocument();
    expect(posts()[0]?.body).toMatchObject({
      person_id: other.person_id,
      channel: 'by_mail',
      continued_benefits_elected: false,
    });
  });

  it('says when the hearings could not be loaded', async () => {
    stubApi({
      permissions: WITH_HEARING_RECORD,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPROVED),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/notice/given`]: () => respond(200, []),
        [HEARINGS]: () => respond(500, {}),
      },
    });
    renderApp(PATH);
    expect(await screen.findByText('The hearings could not be loaded.')).toBeInTheDocument();
  });

  it('explains a problem recording it', async () => {
    stubApi({
      demo: false,
      permissions: WITH_HEARING_RECORD,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPROVED),
        [`/v1/snap/applications/${APPLICATION_ID}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/notice/given`]: () => respond(200, []),
        [HEARINGS]: () => respond(200, []),
      },
      post: () => respond(422, { detail: [{ type: 'future_date' }] }),
    });
    renderApp(PATH);
    await screen.findByText('Eligible');
    await userEvent.type(screen.getByLabelText('The day they asked'), '2099-01-01');
    await userEvent.click(screen.getByRole('button', { name: 'Record the request' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The request date cannot be in the future.',
    );
  });
});

describe('the explanation', () => {
  it('opens the way to what decided, with the law and the figures', async () => {
    await show(DENIED);
    const tests = step('Income and resource limits');
    expect(tests).toHaveAttribute('open');
    const law = within(tests).getByRole('link', { name: '7 CFR 273.10' });
    expect(law).toHaveAttribute('href', 'https://example.org/law');
    expect(law).toHaveAttribute('target', '_blank');
    // A table of figures has no single amount to show; figures without words of ours stay English.
    const figures = within(tests).getByText('Policy figures used (3)').closest('details');
    expect(figures).not.toHaveAttribute('open');
    const [table, amount, unknown] = figures?.querySelectorAll('li') ?? [];
    expect(table).toHaveTextContent(
      /^Gross income limit, 130% of poverty \(in effect from October 1, 2026\)\. A table/,
    );
    expect(amount).toHaveTextContent(/^Lowest monthly benefit: \$24 \(in effect/);
    expect(
      within(unknown as HTMLElement).getByText('A figure described in English'),
    ).toHaveAttribute('lang');
    const decided = screen.getByText(/^Gross income at or below 130%/).closest('li');
    expect(decided).toHaveTextContent(
      '✗ Not met: Gross income at or below 130% of poverty ($9,000 > $2,345). This decided the result',
    );
    expect(decided).toHaveTextContent('Reason code: SNAP-GROSS-OVER');
    expect(screen.getByText(/Resources within the limit/)).toHaveTextContent(
      '✓ Met: Resources within the limit ($812.40 < $3,000)',
    );
  });

  it('names people once, and says what holds up the decision', async () => {
    await show(UNKNOWN);
    const ana = step(/Ana Prueba: Can take part in SNAP/);
    expect(ana).toHaveAttribute('open');
    expect(step('Student rule')).not.toHaveAttribute('open');
    expect(step('Student rule')).toHaveTextContent(/^= Worked out: Student ruleAge: 36Rule/);
    expect(ana).toHaveTextContent(
      '? Not known yet: No disqualification for an intentional program violation. The result waits for this',
    );
    expect(screen.getByText(/Does not affect the decision/).closest('li')).toHaveTextContent(
      'Ana Prueba: Disability, which changes nothing while they do not take part',
    );
    expect(screen.getByText(/\(missing: Whether anyone does migrant/)).toBeInTheDocument();
    expect(screen.getByText('A step the locale files do not know')).toHaveAttribute('lang', 'en');
  });

  it('opens and closes every step', async () => {
    const { container } = await show(APPROVED);
    const open = () => [...container.querySelectorAll('details')].map((d) => d.open);
    expect(new Set(open())).toEqual(new Set([true, false]));
    await userEvent.click(screen.getByRole('button', { name: 'Open all steps' }));
    expect(new Set(open())).toEqual(new Set([true]));
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Close all steps' }));
    expect(new Set(open())).toEqual(new Set([false]));
  });

  it('shows how far a reported value is verified', async () => {
    await show(PENDING);
    expect(screen.getByText(/^Bill: Child support paid/)).toHaveTextContent(
      'Bill: Child support paid; $150; Every month (not verified)',
    );
  });
});

describe('in DEMO MODE', () => {
  it('marks the decision, its benefits, and each figure that nobody has reviewed', async () => {
    const { container } = await show(DEMO);
    const result = under('DEMO MODE Eligible');
    const used = (summary: string) => screen.getByText(summary).closest('details') as HTMLElement;
    expect(result).toHaveTextContent('This is not a real decision, and nobody gets benefits from');
    // All of them, also the one that the explanation does not show.
    const all = within(result).getByText('Figures that nobody has reviewed (3)');
    expect(
      [...(all.parentElement?.querySelectorAll('li') ?? [])].map((i) => i.textContent),
    ).toEqual([
      'Lowest monthly benefit',
      'Ages and hours of the work registration rules',
      'snap.not_in_the_locale_files',
    ]);
    expect(under('DEMO MODE Benefits')).toHaveTextContent('Each month$668');
    const some = used('Policy figures used (2)');
    expect(some).toHaveTextContent(/^DEMO MODE Policy figures used/);
    const [minimum, days] = some.querySelectorAll('li');
    expect(minimum).toHaveTextContent(/^DEMO MODE Lowest monthly benefit: \$24/);
    expect(days).toHaveTextContent(/^Days within which expedited benefits are due: 7/);
    expect(used('Policy figures used (1)')).toHaveTextContent(/^Policy figures used/);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('keeps the mark of a decision when the system is no longer in DEMO MODE', async () => {
    await show(DEMO);
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
    expect(under('DEMO MODE Eligible')).toBeInTheDocument();
  });

  it('puts no mark on a decision that uses only reviewed figures', async () => {
    await show(DENIED, true);
    expect(await screen.findByRole('complementary', { name: 'DEMO MODE' })).toBeInTheDocument();
    expect(screen.getByRole('main')).not.toHaveTextContent('DEMO MODE');
  });

  it('says so in Spanish', async () => {
    await i18n.changeLanguage('es');
    const { container } = await show(DEMO);
    expect(under('MODO DEMO Cumple los requisitos')).toHaveTextContent(
      'Esta no es una decisión real y nadie recibe beneficios por ella.',
    );
    expect(under('MODO DEMO Beneficios')).toBeInTheDocument();
    expect(container).not.toHaveTextContent('DEMO MODE');
  });
});

describe('who may see it', () => {
  it('asks a signed-out visitor to sign in and brings them back', async () => {
    const { asked } = stub(APPROVED);
    const { manager } = renderApp(PATH, fakeManager());
    expect(await screen.findByText(/^Sign in to see this decision/)).toBeInTheDocument();
    await userEvent.click(
      within(screen.getByRole('main')).getByRole('button', { name: 'Sign in' }),
    );
    expect(manager.signinRedirect).toHaveBeenCalledWith(PATH);
    expect(asked()).toEqual(BEFORE_SIGN_IN);
  });

  it('reads nothing for someone who may not see decisions', async () => {
    const { reads } = stubApi({ permissions: ASSISTER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your account cannot see decisions');
    expect(reads()).toEqual([]);
  });

  it('says that it is loading', async () => {
    stubApi({
      permissions: WORKER,
      get: { [`/v1${PATH}`]: () => new Promise(() => undefined) },
    });
    renderApp(PATH);
    expect(await screen.findByText('Loading the decision…')).toHaveAttribute('role', 'status');
  });

  it.each([
    [404, 'There is no decision with this number.'],
    [422, 'There is no decision with this number.'],
    [500, 'The decision could not be loaded.'],
  ])('explains a %i', async (status, message) => {
    const { reads } = stubApi({
      permissions: WORKER,
      get: { [`/v1${PATH}`]: () => respond(status, { detail: 'x' }) },
    });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(reads()).toHaveLength(1);
  });
});

describe('privacy', () => {
  it('reads once, and keeps nothing after signing out', async () => {
    const { fetchMock, reads } = stub(DENIED);
    const { manager, queryClient } = renderApp(PATH);
    await screen.findByText('Not eligible');
    // Returning to the tab would read stale data again, a moment later.
    await act(async () => {
      window.dispatchEvent(new Event('visibilitychange'));
      await new Promise((resolve) => setTimeout(resolve));
    });
    expect(reads()).toEqual([
      `/api/v1${PATH}`,
      `/api/v1/snap/applications/${APPLICATION_ID}`,
      `/api/v1${PATH}/notice/given`,
    ]);
    for (const [url, init] of fetchMock.mock.calls.filter(([url]) => url !== '/api/healthz'))
      expect(init?.headers, url).toMatchObject({ Authorization: 'Bearer synthetic-access-token' });
    act(() => manager.emitUnloaded());
    await vi.waitFor(() =>
      expect(JSON.stringify(queryClient.getQueryCache().findAll({ queryKey: ['private'] }))).toBe(
        '[]',
      ),
    );
    expect(screen.getByRole('main')).not.toHaveTextContent('Prueba');
    expect(localStorage).toHaveLength(0);
    expect(sessionStorage).toHaveLength(0);
    expect(JSON.stringify(window.history.state) + document.title).not.toContain('Prueba');
  });
});
