/** A person's case view (#48). Synthetic people only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { StaffCase, RecordHistory, RecordVersion } from '../lib/people';
import { uuid } from '../test/decisions';
import { click, noTmsisRecords, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import {
  LTSS_APPLICATION,
  LTSS_APPLICATION_ID,
  LTSS_DECISION,
  MSP_DECISION,
  ROSA,
  TOMAS,
} from '../test/ssi';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const SNAP_APPLICATION = uuid(901);

const CASE: StaffCase = {
  death: null,
  medicare_number: null,
  renewals: [],
  person_id: ROSA,
  given_name: 'Rosa',
  family_name: 'Prueba',
  applications: [
    {
      application_id: LTSS_APPLICATION_ID,
      program: 'non_magi_medicaid',
      kind: 'ltss',
      application_date: '2026-11-04',
      status: 'submitted',
      applicant: true,
    },
    {
      application_id: SNAP_APPLICATION,
      program: 'snap',
      kind: 'snap',
      application_date: '2026-03-02',
      status: 'submitted',
      applicant: false,
    },
  ],
  coverage: [
    {
      program: 'msp',
      eligibility_group: 'qmb',
      start: '2026-12-01',
      end: '2027-12-01',
      determination_id: MSP_DECISION,
      ended_by_determination_id: null,
      goes_on: false,
    },
  ],
  determinations: [
    {
      determination_id: LTSS_DECISION,
      application_id: LTSS_APPLICATION_ID,
      program: 'non_magi_medicaid',
      rule_id: 'ltss.application',
      month: '2026-11-01',
      created_at: '2026-11-20T15:00:00Z',
      outcome: 'fail',
      demo: true,
      about_them: true,
    },
    {
      determination_id: MSP_DECISION,
      application_id: null,
      program: 'msp',
      rule_id: 'msp.application',
      month: '2026-12-01',
      created_at: '2026-11-19T15:00:00Z',
      outcome: 'pass',
      demo: false,
      about_them: false,
    },
  ],
};

const version = (more: Partial<RecordVersion>): RecordVersion => ({
  version: uuid(950),
  answers: {},
  source: 'self_attested',
  reported_on: '2026-11-04',
  verification: 'unverified',
  without_proof: [],
  proved: [],
  contradicted_by: null,
  contradicted_on: null,
  valid_from: '2026-11-04',
  valid_to: null,
  recorded_at: '2026-11-04T15:00:00Z',
  recorded_by: 'worker-0001',
  superseded_at: null,
  ruled_out: false,
  ...more,
});

const record = (n: number, kind: RecordHistory['kind'], ...versions: RecordVersion[]) => ({
  record_id: uuid(n),
  series_id: uuid(n),
  kind,
  person_id: ROSA,
  on_record: true,
  versions,
});

const RECORDS: RecordHistory[] = [
  record(961, 'medicare', version({ answers: { part: 'a', premium_free: true } })),
  record(
    962,
    'level-of-care',
    version({ answers: { level: 'highest', assessed_by: 'eohhs', assessed_on: '2026-10-20' } }),
  ),
  record(
    963,
    'asset-transfer',
    version({
      answers: { equity_value: '30000.00', received: '0', returned: '0', exemption: null },
      valid_from: '2025-03-10',
    }),
  ),
  record(
    964,
    'income',
    version({
      version: uuid(971),
      answers: { type: 'social_security', amount: '1500.00', frequency: 'monthly' },
      superseded_at: '2026-11-10T15:00:00Z',
    }),
    version({
      version: uuid(972),
      answers: { type: 'social_security', amount: '1620.00', frequency: 'monthly' },
      recorded_at: '2026-11-10T15:00:00Z',
      recorded_by: null,
    }),
  ),
  {
    ...record(
      965,
      'relationships',
      version({ answers: { kind: 'spouse', a: ROSA, b: TOMAS } }),
      version({
        answers: { kind: 'spouse', a: ROSA, b: TOMAS },
        recorded_at: '2026-11-12T15:00:00Z',
        ruled_out: true,
        verification: 'discrepant',
        contradicted_by: 'caseworker',
        contradicted_on: '2026-11-12',
      }),
    ),
    on_record: false,
  },
];

function show(found: StaffCase = CASE, permissions = WORKER) {
  stubApi({
    permissions,
    get: {
      [`/v1/people/${ROSA}`]: () => respond(200, found),
      [`/v1/people/${ROSA}/history`]: () => respond(200, { records: RECORDS }),
      [`/v1/people/${ROSA}/representatives`]: () => respond(200, { representatives: [] }),
    },
  });
  return renderApp(`/people/${ROSA}`);
}

const section = (name: string) =>
  within(screen.getByRole('heading', { level: 2, name }).closest('section') as HTMLElement);

describe("a person's case", () => {
  it('shows their coverage, applications and decisions', async () => {
    const { container } = show();
    expect(await screen.findByText('Rosa Prueba')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: "A person's case" })).toBeInTheDocument();

    const coverage = section('Coverage');
    expect(
      coverage.getByText(
        /QMB \(Qualified Medicare Beneficiary\): from December 1, 2026 to November 30, 2027/,
      ),
    ).toBeInTheDocument();
    expect(coverage.getByRole('link', { name: 'The decision that granted it' })).toHaveAttribute(
      'href',
      `/determinations/${MSP_DECISION}`,
    );

    const applications = section('Applications');
    const rows = applications.getAllByRole('row').slice(1);
    expect(rows.map((r) => r.textContent)).toEqual([
      'Medicaid long-term services and supportsNovember 4, 2026The applicantOpen',
      'SNAPMarch 2, 2026Someone on the applicationOpen',
    ]);
    const open = applications.getAllByRole('link', { name: 'Open' });
    expect(open.map((l) => l.getAttribute('href'))).toEqual([
      `/ltss/applications/${LTSS_APPLICATION_ID}`,
      `/snap/applications/${SNAP_APPLICATION}`,
    ]);

    const decisions = section('Decisions');
    const [ltss, msp] = decisions.getAllByRole('listitem') as [HTMLElement, HTMLElement];
    expect(ltss).toHaveTextContent(/^DEMO/);
    expect(within(ltss).getByRole('link')).toHaveAttribute(
      'href',
      `/determinations/${LTSS_DECISION}`,
    );
    expect(msp).toHaveTextContent('about someone else, with facts about this person in it');
    expect(msp).not.toHaveTextContent('DEMO');

    await screen.findByText('Medicare Part A');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when coverage goes on while its renewal is decided (#45)', async () => {
    show({ ...CASE, coverage: CASE.coverage.map((c) => ({ ...c, goes_on: true })) });
    expect(await screen.findByText('Rosa Prueba')).toBeInTheDocument();
    expect(
      section('Coverage').getByText(
        /QMB \(Qualified Medicare Beneficiary\): from December 1, 2026\. The period ended on November 30, 2027, and the coverage goes on until its renewal is decided\./,
      ),
    ).toBeInTheDocument();
  });

  it('shows every version of every record', async () => {
    show();
    await screen.findByRole('heading', { level: 2, name: 'Records over time' });
    const records = section('Records over time');
    await records.findByText('Medicare Part A');
    const card = (title: string) =>
      within(records.getByRole('heading', { level: 3, name: title }).closest('li') as HTMLElement);

    expect(card('Medicare Part A').getByText('Without a premium').nextSibling).toHaveTextContent(
      'Yes',
    );
    const care = card('Level of care');
    expect(care.getByText('Level of care found').nextSibling).toHaveTextContent('Highest');
    expect(care.getByText('Assessed by').nextSibling).toHaveTextContent('EOHHS');
    const gift = card('An asset given away or sold on March 10, 2025');
    expect(gift.getByText('What it was worth').nextSibling).toHaveTextContent('$30,000');
    expect(gift.getByText('True from March 10, 2025')).toBeInTheDocument();

    const income = card('Income: Social Security (retirement, survivors or disability)');
    const [first, second] = income.getAllByRole('listitem') as [HTMLElement, HTMLElement];
    expect(first).toHaveTextContent(/Recorded .* by worker-0001/);
    expect(first).toHaveTextContent('$1,500');
    expect(first).toHaveTextContent(/Replaced/);
    expect(second).toHaveTextContent('$1,620');
    expect(second).toHaveTextContent('someone the audit log does not name');

    const spouse = card('How two people are related');
    expect(spouse.getByText(/No longer on record/)).toBeInTheDocument();
    const [said, ruledOut] = spouse.getAllByRole('listitem') as [HTMLElement, HTMLElement];
    expect(said).toHaveTextContent('another person');
    expect(said).not.toHaveTextContent('Tomás');
    expect(ruledOut).toHaveTextContent(/Ruled out .* by worker-0001/);
  });

  it('says what is missing when nothing is on record', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1/people/${ROSA}`]: () =>
          respond(200, {
            ...CASE,
            given_name: null,
            family_name: null,
            applications: [],
            coverage: [],
            determinations: [],
          }),
        [`/v1/people/${ROSA}/history`]: () => respond(200, { records: [] }),
      },
    });
    renderApp(`/people/${ROSA}`);
    expect(await screen.findByText('No name on record')).toBeInTheDocument();
    expect(screen.getByText(/No decision has made this person eligible/)).toBeInTheDocument();
    expect(screen.getByText('This person is on no application.')).toBeInTheDocument();
    expect(screen.getByText('Nothing has been decided about this person yet.')).toBeInTheDocument();
    expect(await screen.findByText('Nothing is on record about this person.')).toBeInTheDocument();
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    show();
    expect(await screen.findByRole('heading', { level: 2, name: 'Cobertura' })).toBeInTheDocument();
    expect(await screen.findByText('Medicare Parte A')).toBeInTheDocument();
  });

  it('says when nobody has the number', async () => {
    stubApi({ permissions: WORKER });
    renderApp(`/people/${ROSA}`);
    expect(await screen.findByText('Nobody with this number is on record.')).toBeInTheDocument();
  });

  it('says when a record cannot be loaded', async () => {
    stubApi({
      permissions: WORKER,
      get: { [`/v1/people/${ROSA}`]: () => respond(200, CASE) },
    });
    renderApp(`/people/${ROSA}`);
    expect(await screen.findByText(/The records could not be loaded/)).toBeInTheDocument();
  });

  it('is only for those who may see decisions', async () => {
    show(CASE, ['person:read', 'person:write']);
    expect(await screen.findByText(/can't see a person's case/)).toBeInTheDocument();
  });
});

describe('the way to a case', () => {
  it('is beside each person on an application', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1/ltss/applications/${LTSS_APPLICATION_ID}`]: () => respond(200, LTSS_APPLICATION),
        [`/v1/ltss/applications/${LTSS_APPLICATION_ID}/determinations`]: () => respond(200, []),
      },
    });
    renderApp(`/ltss/applications/${LTSS_APPLICATION_ID}`);
    const link = await screen.findByRole('link', { name: 'See the case of Rosa Prueba' });
    expect(link).toHaveAttribute('href', `/people/${ROSA}`);
    expect(screen.getByRole('link', { name: 'See the case of Tomás Prueba' })).toHaveAttribute(
      'href',
      `/people/${TOMAS}`,
    );
  });
});

describe('what a worker records about a person', () => {
  const RECORDS_TOO = [...WORKER, 'evidence:record'];
  const path = `/v1/people/${ROSA}`;

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-24T17:00:00Z') });
  });
  afterEach(() => vi.useRealTimers());

  /** The page of a person whose case is what `now` says each time it is read. */
  function record(now: () => StaffCase, answer: () => Promise<unknown>, permissions = RECORDS_TOO) {
    const stubbed = stubApi({
      permissions,
      post: answer,
      put: answer,
      get: {
        [path]: () => respond(200, now()),
        [`${path}/history`]: () => respond(200, { records: [] }),
        ...noTmsisRecords(ROSA),
        [`${path}/representatives`]: () => respond(200, { representatives: [] }),
      },
    });
    return { ...stubbed, ...renderApp(`/people/${ROSA}`) };
  }
  const died = { died_on: '2026-12-10', reported_by: 'family', confirmed: true } as const;
  const choose = (
    name: string,
    option: string,
    scope: { getByLabelText: typeof screen.getByLabelText } = screen,
  ) => userEvent.selectOptions(scope.getByLabelText(name), option);

  async function fillDeath(day: string, source: string) {
    await click('Record a death');
    const death = section('Death');
    await userEvent.type(death.getByLabelText('Day they died'), day);
    await choose('Who reported it', 'Family', death);
    await choose('How do you know?', source, death);
    await click('Record the death');
  }

  it('records a confirmed death and leads to the decisions it made', async () => {
    let found: StaffCase = CASE;
    const { posts, container } = record(
      () => found,
      () => {
        found = { ...CASE, death: died };
        const month = { application_id: SNAP_APPLICATION, month: '2027-01-01', waiting: null };
        return respond(201, {
          lineage_id: uuid(1),
          decided: [
            { ...month, determination_ids: [MSP_DECISION] },
            { ...month, application_id: uuid(3), determination_ids: [], waiting: 'some_code' },
          ],
        });
      },
    );
    expect(await screen.findByText('No death is on record.')).toBeInTheDocument();
    await click('Record a death');
    expect(await axeViolations(container)).toEqual([]);
    await click('Cancel');
    await fillDeath('2026-12-10', 'A document, such as a death certificate');

    const panel = section('Death');
    expect(await panel.findByText('Died on December 10, 2026. Confirmed.')).toBeInTheDocument();
    expect(posts().map(({ url, body }) => [url, body])).toEqual([
      [`/api${path}/death`, { died_on: '2026-12-10', reported_by: 'family', source: 'document' }],
    ]);
    const said = panel.getByRole('status');
    expect(said).toHaveTextContent('the coverage ends only then');
    expect(within(said).getByRole('link', { name: 'Open the decision' })).toHaveAttribute(
      'href',
      `/determinations/${MSP_DECISION}`,
    );
    expect(said).toHaveTextContent('January 2027: it could not be decided yet.');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says that a report nobody confirmed ends nothing', async () => {
    record(
      () => CASE,
      () => respond(201, { lineage_id: uuid(1), decided: [] }),
    );
    await screen.findByText('No death is on record.');
    await fillDeath('2026-12-10', 'Someone who knows them told us');
    expect(await screen.findByText(/It is not confirmed, so nothing was decided/)).toBeVisible();
    expect(screen.queryByText('There was no coverage to decide.')).toBeNull();
  });

  it('asks for every answer, and for a day that is not in the future', async () => {
    const { posts } = record(
      () => CASE,
      () => respond(500, {}),
    );
    await screen.findByText('No death is on record.');
    await click('Record a death');
    await click('Record the death');
    expect(screen.getByRole('alert')).toHaveTextContent('Answer every question.');
    await click('Cancel');
    await fillDeath('2026-12-25', 'I found it out myself');
    expect(screen.getByRole('alert')).toHaveTextContent('The day cannot be in the future.');
    expect(posts()).toEqual([]);
  });

  it.each([
    [422, 'before_birth', 'The day is before the date of birth on record.'],
    [409, 'already_recorded', 'A death is on record already.'],
    [404, 'person not found', 'is no longer on record'],
    [500, 'Internal Server Error', 'It could not be recorded.'],
  ])('puts a refusal in words: %s %s', async (status, detail, words) => {
    record(
      () => CASE,
      () => respond(status, { detail }),
    );
    await screen.findByText('No death is on record.');
    await fillDeath('1920-12-10', 'I found it out myself');
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
    expect(screen.getByLabelText('Day they died')).toHaveValue('1920-12-10');
  });

  it('takes a death back that was reported in error', async () => {
    let found: StaffCase = { ...CASE, death: { ...died, confirmed: false } };
    const { posts } = record(
      () => found,
      () => {
        found = CASE;
        return respond(200, { decided: [] });
      },
    );
    expect(
      await screen.findAllByText(/Reported to have died on December 10, 2026\. Not confirmed/),
    ).toHaveLength(2);
    await click('The death was reported in error, or a detail is wrong');
    await choose('What shows that it was wrong?', 'Social Security’s data');
    await click('Take the death off the record');
    expect(await screen.findByText('No death is on record.')).toBeInTheDocument();
    expect(screen.getByText('The death was taken off the record.')).toBeInTheDocument();
    expect(posts().map(({ url, body }) => [url, body])).toEqual([
      [`/api${path}/death/retraction`, { source: 'ssa_sves' }],
    ]);
  });

  it('records a Medicare number and never shows it again', async () => {
    let found: StaffCase = CASE;
    const { puts, container } = record(
      () => found,
      () => {
        found = { ...CASE, medicare_number: 'verified' };
        return respond(200, { changed: true, verified: true });
      },
    );
    await screen.findByText('No Medicare number is on record.');
    await click('Add the Medicare number');
    await click('Record the number');
    expect(screen.getByRole('alert')).toHaveTextContent('Enter the number');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.type(screen.getByLabelText('Medicare number'), ' 1EG4-TE5-MK73 ');
    await choose(
      'How do you know?',
      'I saw the card, or a letter from Medicare or Social Security',
      section('Medicare number'),
    );
    await click('Record the number');
    expect(await screen.findByText(/number is on record and proved/)).toBeInTheDocument();
    expect(screen.getByText('The number was recorded.')).toBeInTheDocument();
    expect(puts()).toEqual([
      {
        url: `/api${path}/medicare-number`,
        body: { number: '1EG4-TE5-MK73', source: 'document' },
      },
    ]);
    await click('Replace the Medicare number');
    expect(screen.getByLabelText('Medicare number')).toHaveValue('');
    expect(document.body.textContent).not.toContain('1EG4');
  });

  it.each([
    [422, 'medicare_number_invalid', 'This is not a Medicare number.'],
    [409, 'medicare_number_in_use', 'on record for someone else'],
  ])('says why a number is refused: %s %s', async (status, type, words) => {
    record(
      () => ({ ...CASE, medicare_number: 'unverified' }),
      () => respond(status, { detail: { type, msg: 'x' } }),
    );
    await screen.findByText(/on record, but not proved/);
    await click('Replace the Medicare number');
    await userEvent.type(screen.getByLabelText('Medicare number'), '1EG4');
    await choose('How do you know?', 'The person told us', section('Medicare number'));
    await click('Record the number');
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
  });

  it('says when the number was on record already', async () => {
    record(
      () => ({ ...CASE, medicare_number: 'verified' }),
      () => respond(200, { changed: false, verified: true }),
    );
    await screen.findByText(/on record and proved/);
    await click('Replace the Medicare number');
    await userEvent.type(screen.getByLabelText('Medicare number'), '1EG4TE5MK73');
    await choose('How do you know?', 'The person told us', section('Medicare number'));
    await click('Record the number');
    expect(await screen.findByText(/on record already. Nothing changed/)).toBeInTheDocument();
  });

  it('offers neither to someone who may only read, who still sees a death', async () => {
    record(
      () => ({ ...CASE, death: died }),
      () => respond(500, {}),
      ['determination:read'],
    );
    expect(await screen.findByText('Died on December 10, 2026. Confirmed.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Medicare number' })).toBeNull();
    expect(screen.queryByRole('button', { name: /death/ })).toBeNull();
  });

  it('shows what is to be renewed and what is late', async () => {
    const renewals = [
      { program: 'msp', last_day: '2026-11-30', application_id: uuid(999) },
      { program: 'snap', last_day: '2027-02-28', application_id: SNAP_APPLICATION },
    ];
    record(
      () => ({ ...CASE, renewals }),
      () => respond(500, {}),
    );
    await screen.findByText('Rosa Prueba');
    const [late, due] = section('Renewals').getAllByRole('listitem') as [HTMLElement, HTMLElement];
    expect(late).toHaveTextContent('the period ended on November 30, 2026, and the renewal is not');
    expect(within(late).queryByRole('link')).toBeNull(); // an application the page doesn't list
    expect(due).toHaveTextContent('SNAP: renew by February 28, 2027.');
    expect(within(due).getByRole('link')).toHaveAttribute(
      'href',
      `/snap/applications/${SNAP_APPLICATION}`,
    );
  });
});

describe('community engagement and a death among the records', () => {
  it('shows the answers for a month, what excludes someone, and who reported a death', async () => {
    const month = version({
      answers: {
        ...{ work_hours: '82.5', community_service_hours: null, work_program_hours: null },
        ...{ education: 'half_time', credit_hours: null, class_hours: null },
        hardship: ['disaster', 'inpatient'],
      },
      valid_from: '2026-12-01',
      valid_to: '2027-01-01',
    });
    const bare = version({ answers: { work_hours: '0', hardship: [] }, valid_from: '2027-01-01' });
    const excluded = version({ answers: { medically_frail: true, caregiver: false } });
    const death = version({ answers: { reported_by: 'facility' }, valid_from: '2026-12-10' });
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1/people/${ROSA}`]: () => respond(200, CASE),
        [`/v1/people/${ROSA}/history`]: () =>
          respond(200, {
            records: [
              record(981, 'community-engagement', month),
              record(982, 'community-engagement', bare),
              record(983, 'community-engagement-exclusion', excluded),
              record(984, 'death', death),
            ],
          }),
      },
    });
    renderApp(`/people/${ROSA}`);
    const heading = await screen.findByRole('heading', {
      name: 'Work and community engagement in December 2026',
    });
    const december = heading.closest('li') as HTMLElement;
    expect(december).toHaveTextContent('Hours of work in the month82.5');
    expect(december).toHaveTextContent('SchoolHalf time');
    expect(december).toHaveTextContent(
      'A declared disaster where they live, A stay in a hospital or another facility',
    );
    expect(december).not.toHaveTextContent('Credit hours');
    const january = screen.getByRole('heading', { name: /engagement in January 2027/ });
    expect(january.closest('li')).toHaveTextContent('Hours of work in the month0');
    expect(screen.getByText(/Are they medically frail/).nextSibling).toHaveTextContent('Yes');
    expect(screen.getByText(/Do they care for a child/).nextSibling).toHaveTextContent('No');
    expect(screen.queryByText('Do they work seasonally?')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Died on December 10, 2026' })).toBeInTheDocument();
    expect(screen.getByText('The facility they lived in')).toBeInTheDocument();
  });
});
