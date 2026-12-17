import { describe, expect, it } from 'vitest';

import {
  emptyDraft,
  fromIssue,
  newIncome,
  newResource,
  toRequest,
  validate,
  type SsiDraft,
} from './draft';

const person = {
  given_name: 'Rosa',
  family_name: 'Prueba',
  birth_date: '1955-03-14',
  citizenship_status: 'us_citizen',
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
      'people-1-citizenship_status',
      'people-1-disabled',
      'spouse_applying',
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
