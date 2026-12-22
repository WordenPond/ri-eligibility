/** A person's case view (#48). Synthetic people only. */
import { cleanup, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Case, RecordHistory, RecordVersion } from '../lib/people';
import { uuid } from '../test/decisions';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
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

const CASE: Case = {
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

function show(found: Case = CASE, permissions = WORKER) {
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
