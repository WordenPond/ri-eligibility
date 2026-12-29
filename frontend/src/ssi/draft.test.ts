import { describe, expect, it } from 'vitest';

import {
  emptyDraft,
  fromIssue,
  newCost,
  newIncome,
  newResource,
  newTransfer,
  toRequest,
  validate,
  type SsiDraft,
} from './draft';

const person = {
  given_name: 'Rosa',
  family_name: 'Prueba',
  birth_date: '1955-03-14',
  citizenship_status: 'us_citizen',
  status_since: '',
  prior_status: '',
  military_connection: '' as const,
  disabled: 'no',
  part_a: 'premium_free',
  part_b: 'yes',
  part_b_immunosuppressive_only: '',
  may_buy_part_a_after_work: '',
  disabled_by: '',
  blind_by: '',
} as const;

const filled = (more: Partial<SsiDraft> = {}): SsiDraft => ({
  ...emptyDraft('msp', '00000000-0000-4000-8000-000000000999'),
  application_date: '2026-11-04',
  applicant: { ...person },
  has_spouse: 'no',
  extra_help: 'no',
  ...more,
});

describe('checks before sending', () => {
  it('finds nothing wrong with a complete application', () => {
    expect(validate(filled())).toEqual([]);
  });

  it('asks for what has to be answered, and only that', () => {
    const errors = validate({ ...emptyDraft('msp'), application_date: '' });
    expect(errors.map((e) => `${e.id} ${e.code}`)).toEqual([
      'application_date required',
      'people-0-given_name required',
      'people-0-family_name required',
      'people-0-birth_date required',
      'people-0-citizenship_status required',
      'people-0-disabled required',
      'has_spouse required',
      'extra_help required',
    ]);
  });

  it('checks dates', () => {
    const errors = validate(
      filled({
        application_date: '2999-01-01',
        applicant: { ...person, birth_date: '1955-02-30x' },
        extra_help: 'yes',
      }),
    );
    expect(errors.map((e) => `${e.id} ${e.code}`)).toEqual([
      'application_date futureDate',
      'people-0-birth_date date',
      'extra_help_filed_on required',
    ]);
  });

  it('asks about the spouse only when there is one', () => {
    const errors = validate(filled({ has_spouse: 'yes' }));
    expect(errors.map((e) => e.id)).toEqual([
      'people-1-given_name',
      'people-1-family_name',
      'people-1-birth_date',
      'people-1-disabled',
      'spouse_applying',
    ]);
  });

  it('asks a spouse for their status only when they apply', () => {
    const asked = (change: Partial<SsiDraft>) =>
      validate(filled({ has_spouse: 'yes', ...change })).some(
        (e) => e.id === 'people-1-citizenship_status',
      );
    expect(asked({ spouse_applying: 'yes' })).toBe(true);
    expect(asked({ spouse_applying: 'no' })).toBe(false);
    expect(asked({ kind: 'ltss', spouse_applying: 'yes' })).toBe(true);
  });

  it('asks a noncitizen about service, and lets the date stay open', () => {
    const errors = (change: object) =>
      validate(filled({ applicant: { ...person, citizenship_status: 'refugee', ...change } })).map(
        (e) => `${e.id} ${e.code}`,
      );
    expect(errors({})).toEqual(['people-0-military_connection required']);
    expect(errors({ military_connection: 'no' })).toEqual([]);
    expect(errors({ military_connection: 'no', status_since: '2999-01-01' })).toEqual([
      'people-0-status_since futureDate',
    ]);
  });

  it('checks each income and resource', () => {
    const errors = validate(
      filled({
        income: [
          { ...newIncome(), person: 'spouse', type: 'wages', amount: '12,50', frequency: 'hourly' },
          {
            ...newIncome(),
            person: 'applicant',
            type: 'self_employment',
            amount: '900',
            frequency: 'monthly',
            business_expenses: 'some',
          },
          {
            ...newIncome(),
            person: 'applicant',
            type: 'wages',
            amount: '20',
            frequency: 'hourly',
            hours_per_week: '200',
          },
        ],
        resources: [{ ...newResource(), owner: 'both', type: 'savings', value: '' }],
      }),
    );
    expect(errors.map((e) => `${e.id} ${e.code}`)).toEqual([
      'income-0-person required', // there is no spouse
      'income-0-amount amount',
      'income-0-hours_per_week required',
      'income-1-business_expenses amount',
      'income-2-hours_per_week hours',
      'resources-0-owners required', // nobody to share it with
      'resources-0-value required',
    ]);
  });
});

describe('the request', () => {
  it('names the applicant and leaves open what nobody knows', () => {
    const request = toRequest(
      filled({
        applicant: { ...person, part_a: '', part_b: '', part_b_immunosuppressive_only: 'yes' },
      }),
    );
    expect(request).toEqual({
      application_date: '2026-11-04',
      applicant: 'applicant',
      people: [
        {
          ref: 'applicant',
          given_name: 'Rosa',
          family_name: 'Prueba',
          birth_date: '1955-03-14',
          citizenship_status: 'us_citizen',
          disabled: false,
          applying: true,
          medicare: {
            part_a: null,
            part_b: null,
            // Asked only of someone with Part B.
            part_b_immunosuppressive_only: null,
            may_buy_part_a_after_work: null,
          },
        },
      ],
      spouse: null,
      income: [],
      resources: [],
      extra_help_filed_on: null,
      objected_to_msp_application: null,
      submission_key: '00000000-0000-4000-8000-000000000999',
    });
  });

  it('sends what a permanent resident said, and never an answer no longer asked', () => {
    const said = {
      ...person,
      status_since: '2024-05-20',
      prior_status: 'refugee',
      military_connection: 'no' as const,
    };
    const sent = (citizenship_status: string) => {
      const p = toRequest(filled({ applicant: { ...said, citizenship_status } })).people[0];
      return [p?.citizenship_status, p?.status_since, p?.prior_status, p?.military_connection];
    };
    expect(sent('lawful_permanent_resident')).toEqual([
      'lawful_permanent_resident',
      '2024-05-20',
      'refugee',
      false,
    ]);
    expect(sent('cofa_migrant')).toEqual(['cofa_migrant', '2024-05-20', undefined, false]);
    expect(sent('us_citizen')).toEqual(['us_citizen', undefined, undefined, undefined]);
  });

  it('has a spouse, their answers, income, shared resources and Extra Help', () => {
    const request = toRequest(
      filled({
        applicant: {
          ...person,
          part_a: 'none',
          may_buy_part_a_after_work: 'no',
          part_b: 'yes',
          part_b_immunosuppressive_only: 'no',
        },
        has_spouse: 'yes',
        spouse: { ...person, given_name: ' Tomás ', disabled: 'yes' },
        spouse_applying: 'no',
        income: [
          {
            ...newIncome(),
            person: 'spouse',
            type: 'wages',
            amount: '$18.50',
            frequency: 'hourly',
            hours_per_week: '20',
          },
          {
            ...newIncome(),
            person: 'applicant',
            type: 'self_employment',
            amount: '1,200',
            frequency: 'monthly',
            business_expenses: '300',
          },
          {
            ...newIncome(),
            person: 'applicant',
            type: 'pension',
            amount: '400',
            frequency: 'monthly',
            business_expenses: '9',
          },
        ],
        resources: [{ ...newResource(), owner: 'both', type: 'savings', value: '5200' }],
        extra_help: 'yes',
        extra_help_filed_on: '2026-10-01',
        objected: 'no',
      }),
    );
    expect(request.spouse).toBe('spouse');
    expect(request.people.map((p) => [p.ref, p.given_name, p.applying, p.disabled])).toEqual([
      ['applicant', 'Rosa', true, false],
      ['spouse', 'Tomás', false, true],
    ]);
    // Nobody asks about the status of a spouse who isn't applying (42 CFR 435.907(e)).
    expect(request.people[1]).not.toHaveProperty('citizenship_status');
    expect(request.people[0]?.medicare).toEqual({
      part_a: 'none',
      part_b: true,
      part_b_immunosuppressive_only: false,
      may_buy_part_a_after_work: false,
    });
    expect(request.income).toEqual([
      {
        person: 'spouse',
        type: 'wages',
        amount: '18.50',
        frequency: 'hourly',
        hours_per_week: '20',
      },
      {
        person: 'applicant',
        type: 'self_employment',
        amount: '1200',
        frequency: 'monthly',
        business_expenses: '300',
      },
      { person: 'applicant', type: 'pension', amount: '400', frequency: 'monthly' },
    ]);
    expect(request.resources).toEqual([
      { owners: ['applicant', 'spouse'], type: 'savings', value: '5200' },
    ]);
    expect([request.extra_help_filed_on, request.objected_to_msp_application]).toEqual([
      '2026-10-01',
      false,
    ]);
  });
});

describe('an application for Medicaid for elders and adults with disabilities', () => {
  const ead = (more: Partial<SsiDraft> = {}): SsiDraft =>
    filled({ kind: 'ead', extra_help: '', ...more });

  it('asks nothing about Medicare or Extra Help', () => {
    expect(validate(ead())).toEqual([]);
    expect(validate({ ...emptyDraft('ead'), application_date: '' }).map((e) => e.id)).not.toContain(
      'extra_help',
    );
  });

  it('sends who found each person disabled or blind, and nothing of Medicare', () => {
    const request = toRequest(
      ead({
        applicant: {
          ...person,
          disabled: 'yes',
          disabled_by: 'ssa',
          blind_by: 'physician_statement',
        },
        has_spouse: 'yes',
        spouse: { ...person, given_name: 'Tomás' },
        spouse_applying: 'yes',
      }),
    );
    expect(request.people).toEqual([
      expect.objectContaining({
        ref: 'applicant',
        disabled: true,
        findings: [
          { type: 'disabled', found_by: 'ssa' },
          { type: 'blind', found_by: 'physician_statement' },
        ],
      }),
      expect.objectContaining({ ref: 'spouse', applying: true, findings: [] }),
    ]);
    expect(request.people.map((p) => 'medicare' in p)).toEqual([false, false]);
    expect('extra_help_filed_on' in request).toBe(false);
    expect('objected_to_msp_application' in request).toBe(false);
  });
});

describe('an application for long-term services and supports', () => {
  const ltss = (more: Partial<SsiDraft> = {}, care: Partial<SsiDraft['ltss']> = {}): SsiDraft => {
    const base = filled({ kind: 'ltss', extra_help: '', ...more });
    return {
      ...base,
      ltss: {
        ...base.ltss,
        setting: 'nursing_facility',
        assessed: 'no',
        medical_expenses: '0',
        share: 'no',
        ...care,
      },
    };
  };

  it('asks about care and the share, whether a spouse asks too, and lets medical expenses stay open', () => {
    expect(validate(ltss())).toEqual([]);
    const empty = ltss(
      { has_spouse: 'yes', spouse: { ...person } },
      {
        setting: '',
        assessed: 'yes',
        medical_expenses: '',
        share: '',
      },
    );
    expect(validate(empty).map((e) => `${e.id} ${e.code}`)).toEqual([
      'spouse_applying required',
      'setting required',
      'level_of_care-level required',
      'share required',
    ]);
  });

  it('checks transfers, costs, the facility and the home', () => {
    const errors = validate(
      ltss(
        {},
        {
          transfers: [{ ...newTransfer(), by: 'spouse', equity_value: 'a lot', returned: 'x' }],
          share: 'yes',
          ssi_1619b: 'no',
          dependent_family: 'no',
          facility_name: 'Synthetic Manor',
          facility_npi: '12345',
          costs: [{ ...newCost(), person: 'applicant', type: 'rent', amount: '' }],
          special: { ...emptyDraft('ltss').ltss.special, guardianship: 'ten' },
          return_certified: 'yes',
        },
      ),
    );
    expect(errors.map((e) => `${e.id} ${e.code}`)).toEqual([
      'transfers-0-by required', // there is no spouse
      'transfers-0-transferred_on required',
      'transfers-0-equity_value amount',
      'transfers-0-returned amount',
      'share-facility-admitted_on required', // both or neither
      'share-facility-npi npi', // ten digits, or none
      'share-expenses-0-amount required',
      'share-special-guardianship amount',
      'share-home-someone_at_home required',
    ]);
  });

  it('refuses health insurance as the spouse’s cost', () => {
    const draft = ltss(
      { has_spouse: 'yes', spouse_applying: 'no', spouse: { ...person, given_name: 'Tomás' } },
      {
        share: 'yes',
        ssi_1619b: 'no',
        dependent_family: 'no',
        costs: [{ ...newCost(), person: 'spouse', type: 'health_insurance_premium', amount: '90' }],
      },
    );
    expect(validate(draft).map((e) => e.id)).toEqual(['share-expenses-0-type']);
  });

  it('keeps what a spouse who asks too gave away and pays off this application', () => {
    const both = ltss(
      {
        has_spouse: 'yes',
        spouse_applying: 'yes',
        spouse: { ...person, given_name: 'Tomás' },
      },
      {
        medical_expenses: '',
        transfers_open: true,
        transfers: [{ ...newTransfer(), by: 'spouse' }], // left over, and not sent
        share: 'yes',
        ssi_1619b: 'no',
        dependent_family: 'no',
        spousal_allowance_ordered: 'x', // no spouse at home, so not asked
        return_certified: 'yes',
        someone_at_home: 'no',
      },
    );
    expect(validate(both)).toEqual([]);
    expect(toRequest(both)).toMatchObject({
      people: [{ applying: true }, { applying: true }],
      medical_expenses: null,
      transfers: null,
      share: { spousal_allowance_ordered: null, home: { return_certified: true } },
    });
    const known = {
      ...both,
      ltss: {
        ...both.ltss,
        transfers_open: false,
        costs: [{ ...newCost(), person: 'spouse' as const, type: 'rent', amount: '1' }],
      },
    };
    expect(validate(known).map((e) => e.id)).toEqual([
      'transfers-0-by',
      'transfers-0-transferred_on',
      'transfers-0-equity_value',
      'share-expenses-0-person',
    ]);
  });

  it('sends care, Medicare, transfers, the months asked for and the share', () => {
    const request = toRequest(
      ltss(
        {
          applicant: { ...person, part_a: 'premium_free', part_b: '' },
          has_spouse: 'yes',
          spouse: { ...person, given_name: 'Tomás' },
          spouse_applying: 'no',
        },
        {
          setting: 'icf_idd',
          assessed: 'yes',
          level: 'icf_iid',
          assessed_on: '2026-10-20',
          medical_expenses: '$120',
          transfers: [
            {
              ...newTransfer(),
              by: 'spouse',
              transferred_on: '2025-03-10',
              equity_value: '30,000',
              received: '5000',
              exemption: 'to_spouse',
            },
          ],
          retroactive_from: '2026-08-01',
          share: 'yes',
          ssi_1619b: 'no',
          dependent_family: 'no',
          facility_name: ' Synthetic Manor ',
          admitted_on: '2026-10-01',
          facility_npi: ' 1234567893 ',
          costs: [{ ...newCost(), person: 'spouse', type: 'rent', amount: '1100' }],
          spousal_allowance_ordered: '400',
          special: { ...emptyDraft('ltss').ltss.special, guardianship: '50' },
          return_certified: 'yes', // only for a single person
          someone_at_home: 'no',
        },
      ),
    );
    expect(request.people.map((p) => [p.ref, p.applying, 'medicare' in p])).toEqual([
      ['applicant', true, false],
      ['spouse', false, false],
    ]);
    expect(request).toMatchObject({
      setting: 'icf_idd',
      level_of_care: { level: 'icf_iid', assessed_by: 'bhddh', assessed_on: '2026-10-20' },
      medicare: { part_a: 'premium_free', part_b: null },
      medical_expenses: '120',
      transfers: [
        {
          by: 'spouse',
          transferred_on: '2025-03-10',
          equity_value: '30000',
          received: '5000',
          exemption: 'to_spouse',
        },
      ],
      retroactive_from: '2026-08-01',
      share: {
        living: null,
        double_room: null,
        ssi_1619b: false,
        dependent_family: false,
        facility: { name: 'Synthetic Manor', admitted_on: '2026-10-01', npi: '1234567893' },
        expenses: [{ person: 'spouse', type: 'rent', amount: '1100' }],
        spousal_allowance_ordered: '400',
        special: { guardianship: '50' },
        home: null,
      },
    });
    expect('returned' in (request.transfers?.[0] ?? {})).toBe(false);
    expect('extra_help_filed_on' in request).toBe(false);
  });

  it('sends care at home, and leaves the share open when not asked', () => {
    const home = toRequest(
      ltss(
        {},
        {
          setting: 'home_and_community',
          assessed: 'yes',
          level: 'high',
          share: 'yes',
          ssi_1619b: 'yes',
          dependent_family: 'no',
          living: 'assisted_living',
          double_room: 'yes',
          facility_name: 'Not asked at home',
        },
      ),
    );
    expect(home.level_of_care).toEqual({ level: 'high', assessed_by: 'eohhs', assessed_on: null });
    expect(home.share).toMatchObject({
      living: 'assisted_living',
      double_room: true,
      facility: null,
      special: null,
      home: null,
    });
    const single = toRequest(
      ltss(
        {},
        {
          share: 'yes',
          ssi_1619b: 'no',
          dependent_family: 'no',
          return_certified: 'no',
          someone_at_home: 'yes',
        },
      ),
    );
    expect(single.share?.home).toEqual({ return_certified: false, someone_at_home: true });
    expect(toRequest(ltss()).share).toBeNull();
    expect(toRequest(ltss()).level_of_care).toBeNull();
  });
});

describe('errors from the API', () => {
  const onPage = (id: string) => ['people-0-medicare-part_a', 'resources-0-owners'].includes(id);

  it.each([
    [['body', 'people', 0, 'medicare', 'part_a'], 'people-0-medicare-part_a'],
    [['body', 'resources', 0, 'owners', 1], 'resources-0-owners'],
    [['body', 'people'], null],
  ])('%j is shown at %s', (loc, id) => {
    expect(fromIssue({ type: 'x', loc, msg: 'In English' }, onPage)).toEqual({
      code: 'server',
      id,
      detail: 'In English',
    });
  });
});
