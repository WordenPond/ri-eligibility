/** What a worker records for the T-MSIS Eligible file, on a person's page (#50). Made-up people
 * and synthetic numbers only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Case } from '../lib/people';
import type { Plan } from '../lib/managedCarePlans';
import { FACT_CODES, type PersonFact, type Residence } from '../lib/personFacts';
import { click, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import { ROSA } from '../test/ssi';

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const CASE: Case = {
  person_id: ROSA,
  given_name: 'Rosa',
  family_name: 'Prueba',
  applications: [],
  coverage: [],
  determinations: [],
};
const PEOPLE = `/v1/people/${ROSA}`;
const HOME: Residence = {
  id: '00000000-0000-4000-8000-000000000501',
  kind: 'home',
  living_arrangement: 'private_residence',
  address: { line1: '1 Example Way', city: 'Providence', state: 'RI', zip5: '02903' },
  valid_from: '2026-10-01',
  valid_to: null,
};
const PLAN: PersonFact = {
  lineage_id: '00000000-0000-4000-8000-000000000502',
  attributes: { plan_id: 'SYN0001', plan_type: 'comprehensive_mco' },
  valid_from: '2026-10-01',
  valid_to: null,
};
const MFP: PersonFact = {
  lineage_id: '00000000-0000-4000-8000-000000000503',
  attributes: { lives_with_family: true, institution: 'nursing_facility', residence: 'apartment' },
  valid_from: '2026-07-01',
  valid_to: null,
};
const EVIDENCE = [...WORKER, 'evidence:record'];
const PLANS: Plan[] = [
  { plan_id: 'SYN0001', name: 'Synthetic Plan A', fein: '00-0000001', trading_partner_id: 'SYNA' },
  { plan_id: 'SYN0002', name: 'Synthetic Plan B', fein: '00-0000002', trading_partner_id: 'SYNB' },
];

function show(
  permissions = EVIDENCE,
  {
    post = () => respond(201, PLAN),
    put = () => respond(200, { changed: true, verified: true }),
    facts = {},
    residences = [HOME],
    plans = () => respond(200, { plans: PLANS }),
  }: {
    post?: (url: string) => Promise<unknown>;
    put?: (url: string) => Promise<unknown>;
    facts?: Record<string, PersonFact[]>;
    residences?: Residence[];
    plans?: () => Promise<unknown>;
  } = {},
) {
  const get: Record<string, () => Promise<unknown>> = {
    [PEOPLE]: () => respond(200, CASE),
    [`${PEOPLE}/history`]: () => respond(200, { records: [] }),
    [`${PEOPLE}/representatives`]: () => respond(200, { representatives: [] }),
    [`${PEOPLE}/residences`]: () => respond(200, { residences }),
    '/v1/managed-care-plans': plans,
  };
  for (const code of FACT_CODES)
    get[`${PEOPLE}/facts/${code}`] = () => respond(200, { facts: facts[code] ?? [] });
  const api = stubApi({ permissions, post, put, get });
  return { ...api, ...renderApp(`/people/${ROSA}`) };
}

const part = async (name: string) =>
  within(
    (await screen.findByRole('heading', { level: 3, name })).closest('section') as HTMLElement,
  );

describe('what is reported to CMS', () => {
  it('lists what is on record, and only a worker who records evidence may add to it', async () => {
    const { container } = show(EVIDENCE, { facts: { managed_care_enrollment: [PLAN] } });
    const addresses = await part('Addresses');
    expect(
      await addresses.findByText(/Home: 1 Example Way, Providence, RI 02903 \(A home\)/),
    ).toBeInTheDocument();
    const plans = await part('Managed care plans');
    expect(
      await plans.findByText(
        "The State's plan number SYN0001 · Kind of plan Comprehensive managed care organization",
      ),
    ).toBeInTheDocument();
    expect(plans.getByText('From October 1, 2026.')).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Medicare number' })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    cleanup();

    show(WORKER, { facts: { managed_care_enrollment: [PLAN] } });
    const readOnly = await part('Managed care plans');
    expect(await readOnly.findByText(/SYN0001/)).toBeInTheDocument();
    expect(readOnly.queryByRole('button')).toBeNull();
    expect(screen.queryByRole('group', { name: 'Medicare number' })).toBeNull();
  });

  it('records a Medicare number and never shows it back', async () => {
    let answer = respond(422, { detail: { type: 'medicare_number_invalid' } });
    const { puts } = show(EVIDENCE, { put: () => answer });
    const box = within(await screen.findByRole('group', { name: 'Medicare number' }));
    await userEvent.click(box.getByRole('button', { name: 'Record the Medicare number' }));
    expect(box.getByRole('alert')).toHaveTextContent('Answer each question');
    await userEvent.type(box.getByLabelText('Medicare number'), '1eg4-te5-mk73');
    await userEvent.selectOptions(box.getByLabelText('How do you know?'), 'document');
    await userEvent.click(box.getByRole('button', { name: 'Record the Medicare number' }));
    expect(await box.findByRole('alert')).toHaveTextContent('That is not a Medicare number');
    answer = respond(409, { detail: { type: 'medicare_number_in_use' } });
    await userEvent.click(box.getByRole('button', { name: 'Record the Medicare number' }));
    expect(await box.findByRole('alert')).toHaveTextContent('recorded for someone else');
    answer = respond(200, { changed: false, verified: true });
    await userEvent.click(box.getByRole('button', { name: 'Record the Medicare number' }));
    expect(await box.findByRole('status')).toHaveTextContent(
      'That number was already recorded. Nothing changed. It counts as checked.',
    );
    expect(box.getByLabelText('Medicare number')).toHaveValue('');
    expect(puts().at(-1)).toEqual({
      url: `/api${PEOPLE}/medicare-number`,
      body: { number: '1EG4TE5MK73', source: 'document' },
    });
  });

  it('records an address, with none only for a home of someone without one', async () => {
    let answer = respond(409, { detail: { type: 'residence_conflict' } });
    const { posts } = show(EVIDENCE, { post: () => answer });
    const addresses = await part('Addresses');
    await userEvent.click(await addresses.findByRole('button', { name: 'Add an address' }));
    await userEvent.selectOptions(addresses.getByLabelText('Kind of address'), 'home');
    await userEvent.selectOptions(addresses.getByLabelText('Where they live'), 'shelter');
    await userEvent.selectOptions(addresses.getByLabelText('How do you know?'), 'self_attested');
    await click('Record the address');
    expect(addresses.getByRole('alert')).toHaveTextContent('Answer each question');
    expect(posts()).toHaveLength(0);
    await userEvent.selectOptions(addresses.getByLabelText('Where they live'), 'homeless');
    await userEvent.clear(addresses.getByLabelText('First day'));
    await userEvent.type(addresses.getByLabelText('First day'), '2026-11-15');
    await click('Record the address');
    expect(await addresses.findByRole('alert')).toHaveTextContent('already recorded from a later');
    expect(posts()[0]?.body).toEqual({
      kind: 'home',
      living_arrangement: 'homeless',
      address: null,
      valid_from: '2026-11-15',
      source: 'self_attested',
    });
    answer = respond(201, HOME);
    await userEvent.selectOptions(addresses.getByLabelText('Kind of address'), 'mailing');
    await userEvent.selectOptions(addresses.getByLabelText('Where they live'), 'private_residence');
    await userEvent.type(addresses.getByLabelText('Street address'), '2 Example Lane');
    await userEvent.type(addresses.getByLabelText('City or town'), 'Cranston');
    await userEvent.type(addresses.getByLabelText('State (two letters)'), 'ri');
    await userEvent.type(addresses.getByLabelText('ZIP code'), '02910');
    await click('Record the address');
    await vi.waitFor(() => expect(addresses.queryByLabelText('Kind of address')).toBeNull());
    expect(posts()[1]?.body).toEqual({
      kind: 'mailing',
      living_arrangement: 'private_residence',
      address: { line1: '2 Example Lane', city: 'Cranston', state: 'RI', zip5: '02910' },
      valid_from: '2026-11-15',
      source: 'self_attested',
    });
  });

  it('records the voluntary answers only as given, and says so', async () => {
    const { posts } = show(EVIDENCE, { post: () => respond(201, PLAN) });
    const answers = await part('Ethnicity and race');
    await userEvent.click(
      await answers.findByRole('button', { name: 'Record their answer about ethnicity and race' }),
    );
    expect(answers.getByText(/You don't have to answer/)).toBeInTheDocument();
    expect(answers.getByText(/Record only what the person says/)).toBeInTheDocument();
    await userEvent.click(answers.getAllByLabelText('Chose not to say')[0] as HTMLElement);
    await userEvent.click(answers.getByLabelText('Puerto Rican')); // instead of not saying
    await userEvent.click(answers.getByLabelText('Other Asian'));
    expect(answers.queryByLabelText('Which origin:')).toBeNull();
    await userEvent.type(answers.getByLabelText('Which race:'), 'Hmong');
    await userEvent.selectOptions(answers.getByLabelText('How do you know?'), 'self_attested');
    await click('Record it'); // which program asked has to be said
    expect(await answers.findByRole('alert')).toHaveTextContent("isn't marked optional");
    expect(posts()).toHaveLength(0);
    await userEvent.click(answers.getByLabelText('SNAP'));
    await click('Record it');
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api${PEOPLE}/facts/race_ethnicity`,
      body: {
        attributes: {
          asked_by: ['snap'],
          ethnicity: ['puerto_rican'],
          race: ['other_asian'],
          race_other: 'Hmong',
        },
        source: 'self_attested',
      },
    });
    expect(posts()[0]?.body).not.toHaveProperty('valid_to');
  });

  it('does not take who asked for an answer', async () => {
    const { posts } = show(EVIDENCE, { post: () => respond(201, PLAN) });
    const answers = await part('Ethnicity and race');
    await userEvent.click(
      await answers.findByRole('button', { name: 'Record their answer about ethnicity and race' }),
    );
    await userEvent.click(answers.getByLabelText('SNAP'));
    await userEvent.selectOptions(answers.getByLabelText('How do you know?'), 'self_attested');
    await click('Record it');
    expect(await answers.findByRole('alert')).toBeInTheDocument();
    expect(posts()).toHaveLength(0);
  });

  it('records a lock-in without services, and says plainly when a code is refused', async () => {
    let answer = respond(422, {
      detail: [{ type: 'not_a_cms_code', loc: ['body', 'attributes', 'services'], msg: 'x' }],
    });
    const { posts } = show(EVIDENCE, { post: () => answer });
    const lock = await part('Lock-in to one provider');
    await userEvent.click(await lock.findByRole('button', { name: 'Add a lock-in' }));
    await userEvent.type(lock.getByLabelText("Provider's number"), 'SYN123');
    await userEvent.type(lock.getByLabelText('CMS provider type (two digits)'), '08');
    await userEvent.type(lock.getByLabelText('CMS types of service (optional)'), '011, 012');
    await userEvent.selectOptions(lock.getByLabelText('How do you know?'), 'caseworker');
    await click('Record it');
    expect(await lock.findByRole('alert')).toHaveTextContent(
      'CMS stopped using types of service after September 30, 2026',
    );
    expect(posts()[0]?.body).toMatchObject({
      attributes: { provider_number: 'SYN123', provider_type: '08', services: ['011', '012'] },
    });
    answer = respond(201, PLAN);
    await userEvent.clear(lock.getByLabelText('CMS types of service (optional)'));
    await click('Record it');
    await vi.waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]?.body).toMatchObject({
      attributes: { provider_number: 'SYN123', provider_type: '08' },
    });
    expect((posts()[1]?.body.attributes as object) ?? {}).not.toHaveProperty('services');
  });

  it('ends Money Follows the Person only with why', async () => {
    const { posts } = show(EVIDENCE, {
      post: () => respond(204, null),
      facts: { money_follows_the_person: [MFP] },
    });
    const mfp = await part('Money Follows the Person');
    expect(
      await mfp.findByText(/Do they live with family\? Yes · Institution they moved from Nursing/),
    ).toBeInTheDocument();
    await userEvent.click(mfp.getByRole('button', { name: 'Record that it ends' }));
    expect(mfp.getByRole('alert')).toHaveTextContent('Answer each question');
    await userEvent.selectOptions(mfp.getByLabelText('Why it ended'), 'reinstitutionalized');
    await userEvent.selectOptions(
      mfp.getByLabelText('Why they went back (optional)'),
      'lost_housing',
    );
    const on = mfp.getByLabelText('First day it no longer holds');
    await userEvent.clear(on);
    await userEvent.type(on, '2026-12-01');
    await userEvent.click(mfp.getByRole('button', { name: 'Record that it ends' }));
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toEqual({
      url: `/api${PEOPLE}/facts/money_follows_the_person/${MFP.lineage_id}/end`,
      headers: expect.anything() as unknown,
      body: {
        ended_on: '2026-12-01',
        attributes: {
          ended_reason: 'reinstitutionalized',
          reinstitutionalized_reason: 'lost_housing',
        },
      },
    });
  });
});

describe('what a worker sees on record', () => {
  it('says when a list could not be loaded', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [PEOPLE]: () => respond(200, CASE),
        [`${PEOPLE}/history`]: () => respond(200, { records: [] }),
        [`${PEOPLE}/representatives`]: () => respond(200, { representatives: [] }),
        [`${PEOPLE}/residences`]: () => respond(500, {}),
        [`${PEOPLE}/facts/phone`]: () => respond(500, {}),
      },
    });
    renderApp(`/people/${ROSA}`);
    const addresses = await part('Addresses');
    expect(await addresses.findByRole('alert')).toHaveTextContent('This could not be loaded.');
    const phones = await part('Telephone numbers');
    expect(await phones.findByRole('alert')).toHaveTextContent('This could not be loaded.');
    expect(addresses.queryByRole('button')).toBeNull();
  });

  it('says when no address is recorded', async () => {
    show(WORKER, { residences: [] });
    const addresses = await part('Addresses');
    expect(await addresses.findByText('No address is recorded.')).toBeInTheDocument();
  });

  it('shows an ended address, and a home without one', async () => {
    const shelter: Residence = {
      ...HOME,
      id: '00000000-0000-4000-8000-000000000511',
      living_arrangement: 'homeless',
      address: null,
      valid_from: '2026-08-01',
      valid_to: '2026-10-01',
    };
    show(WORKER, { residences: [shelter] });
    const addresses = await part('Addresses');
    expect(
      await addresses.findByText(
        'Home: no address (No home) From August 1, 2026 through September 30, 2026.',
      ),
    ).toBeInTheDocument();
  });

  it('shows each kind of answer in words', async () => {
    const fact = (n: number, attributes: PersonFact['attributes'], more = {}): PersonFact => ({
      lineage_id: `00000000-0000-4000-8000-0000000006${String(n).padStart(2, '0')}`,
      attributes,
      valid_from: '2026-10-01',
      valid_to: null,
      ...more,
    });
    show(WORKER, {
      facts: {
        phone: [fact(1, { number: '4015550123', kind: 'cell' })],
        functional_disability: [fact(2, { hearing: false, walking: true })],
        pharmacy_lock_in: [
          fact(3, { provider_number: 'SYN9', provider_type: '08', services: ['011', '012'] }),
          // No first day on record, ended, and no services: only what is there is shown.
          fact(
            4,
            { provider_number: 'SYN8', provider_type: '08', services: [] },
            {
              valid_from: null,
              valid_to: '2026-11-01',
            },
          ),
        ],
        health_home: [
          fact(5, {
            spa_name: 'Synthetic SPA',
            entity_name: 'Synthetic Health Home',
            conditions: ['asthma', 'other'],
            other_condition: 'Synthetic condition',
          }),
        ],
      },
    });
    const phones = await part('Telephone numbers');
    expect(
      await phones.findByText('Telephone number 4015550123 · Kind of number Cell'),
    ).toBeInTheDocument();
    const difficulties = await part('Difficulties with daily activities');
    expect(
      await difficulties.findByText(
        /deaf, or do they have serious difficulty hearing\? No · .*climbing stairs\? Yes/,
      ),
    ).toBeInTheDocument();
    const lock = await part('Lock-in to one provider');
    expect(
      await lock.findByText(
        "Provider's number SYN9 · CMS provider type (two digits) 08 · CMS types of service (optional) 011; 012",
      ),
    ).toBeInTheDocument();
    expect(
      lock.getByText("Provider's number SYN8 · CMS provider type (two digits) 08"),
    ).toBeInTheDocument();
    const homes = await part('Health homes');
    expect(
      await homes.findByText(/Conditions that qualify them Asthma; Another condition/),
    ).toBeInTheDocument();
    // Nobody who only reads may change anything.
    expect(screen.queryByRole('button', { name: 'Record that it ends' })).toBeNull();
  });
});

describe('recording, and what goes wrong', () => {
  it('says a Medicare number was recorded, as said until checked, and when saving failed', async () => {
    let answer = respond(500, {});
    show(EVIDENCE, { put: () => answer });
    const box = within(await screen.findByRole('group', { name: 'Medicare number' }));
    await userEvent.type(box.getByLabelText('Medicare number'), '1EG4TE5MK73');
    await userEvent.selectOptions(box.getByLabelText('How do you know?'), 'self_attested');
    await userEvent.click(box.getByRole('button', { name: 'Record the Medicare number' }));
    expect(await box.findByRole('alert')).toHaveTextContent('It could not be recorded');
    answer = respond(200, { changed: true, verified: false });
    await userEvent.click(box.getByRole('button', { name: 'Record the Medicare number' }));
    expect(await box.findByRole('status')).toHaveTextContent(
      'The Medicare number is recorded. It counts as what the person said, until checked.',
    );
    expect(box.queryByRole('alert')).toBeNull();
  });

  it('sends an apartment and ZIP+4 only when given', async () => {
    const { posts } = show(EVIDENCE, { post: () => respond(201, HOME) });
    const addresses = await part('Addresses');
    await userEvent.click(await addresses.findByRole('button', { name: 'Add an address' }));
    await userEvent.selectOptions(addresses.getByLabelText('Kind of address'), 'temporary');
    await userEvent.selectOptions(addresses.getByLabelText('Where they live'), 'group_home');
    await userEvent.type(addresses.getByLabelText('Street address'), '3 Example Road');
    await userEvent.type(addresses.getByLabelText('Apartment or unit (optional)'), 'Unit 2');
    await userEvent.type(addresses.getByLabelText('City or town'), 'Warwick');
    await userEvent.type(addresses.getByLabelText('State (two letters)'), 'RI');
    await userEvent.type(addresses.getByLabelText('ZIP code'), '02886');
    await userEvent.type(addresses.getByLabelText('ZIP+4 (optional)'), '1234');
    await userEvent.selectOptions(addresses.getByLabelText('How do you know?'), 'document');
    await click('Record the address');
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toMatchObject({
      kind: 'temporary',
      address: {
        line1: '3 Example Road',
        line2: 'Unit 2',
        city: 'Warwick',
        state: 'RI',
        zip5: '02886',
        zip4: '1234',
      },
    });
  });

  it('says plainly why something was not recorded', async () => {
    // Each made only when asked, so that the failed connection is never left unhandled.
    const answers: (() => Promise<unknown>)[] = [
      () => respond(422, { detail: [{ type: 'address_invalid', loc: ['body'], msg: 'x' }] }),
      () => respond(401, {}),
      () => respond(403, {}),
      () => Promise.reject(new TypeError('offline')),
      () => respond(422, { detail: [{ type: 'something_new', loc: ['body'], msg: 'x' }] }),
      () => respond(422, { detail: 'not a list' }),
    ];
    show(EVIDENCE, { post: () => (answers.shift() as () => Promise<unknown>)() });
    const addresses = await part('Addresses');
    await userEvent.click(await addresses.findByRole('button', { name: 'Add an address' }));
    await userEvent.selectOptions(addresses.getByLabelText('Kind of address'), 'home');
    await userEvent.selectOptions(addresses.getByLabelText('Where they live'), 'homeless');
    await userEvent.selectOptions(addresses.getByLabelText('How do you know?'), 'caseworker');
    for (const said of [
      'Check the address: the state is two letters',
      'Your session has ended',
      'You do not have permission to record this.',
      'It could not be recorded. Please try again.',
      'Check the answers: something was not accepted.',
      'Check the answers: something was not accepted.',
    ]) {
      await click('Record the address');
      await vi.waitFor(() => expect(addresses.getByRole('alert')).toHaveTextContent(said));
    }
  });

  it('records a phone number as digits, and difficulties as yes or no', async () => {
    const { posts } = show(EVIDENCE, { post: () => respond(201, PLAN) });
    const phones = await part('Telephone numbers');
    await userEvent.click(await phones.findByRole('button', { name: 'Add a telephone number' }));
    await userEvent.type(phones.getByLabelText('Telephone number'), '(401) 555-0123');
    await userEvent.selectOptions(phones.getByLabelText('Kind of number'), 'home');
    await userEvent.selectOptions(phones.getByLabelText('How do you know?'), 'self_attested');
    await click('Record it');
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toMatchObject({
      attributes: { number: '4015550123', kind: 'home' },
    });

    const difficulties = await part('Difficulties with daily activities');
    await userEvent.click(
      difficulties.getByRole('button', { name: 'Record their answers about difficulties' }),
    );
    await userEvent.selectOptions(difficulties.getByLabelText('How do you know?'), 'self_attested');
    await click('Record it');
    // Nothing answered is nothing to record.
    expect(difficulties.getByRole('alert')).toHaveTextContent('Answer each question');
    const seeing = within(
      difficulties.getByRole('radiogroup', { name: /serious difficulty seeing/ }),
    );
    await userEvent.click(seeing.getByLabelText('No'));
    await click('Record it');
    await vi.waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]?.body).toMatchObject({ attributes: { seeing: false } });
    expect(Object.keys(posts()[1]?.body.attributes as object)).toEqual(['seeing']);
  });

  it('records a plan with its last day, and ends one without asking why', async () => {
    const { posts } = show(EVIDENCE, {
      post: (url) => (url.endsWith('/end') ? respond(404, {}) : respond(201, PLAN)),
      facts: { managed_care_enrollment: [PLAN] },
    });
    const plans = await part('Managed care plans');
    await userEvent.click(await plans.findByRole('button', { name: 'Add a plan' }));
    // Chosen from the plans a policy administrator set up, never typed.
    const plan = await plans.findByLabelText("The State's plan number");
    expect(plan.tagName).toBe('SELECT');
    expect(within(plan).getByRole('option', { name: 'SYN0002: Synthetic Plan B' })).toBeVisible();
    await userEvent.selectOptions(plan, 'SYN0002');
    await userEvent.selectOptions(plans.getByLabelText('Kind of plan'), 'pace');
    await userEvent.type(
      plans.getByLabelText('Last day, if it has ended or will end (optional)'),
      '2027-06-30',
    );
    await userEvent.selectOptions(plans.getByLabelText('How do you know?'), 'caseworker');
    await click('Record it');
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toMatchObject({
      attributes: { plan_id: 'SYN0002', plan_type: 'pace' },
      valid_to: '2027-06-30',
    });
    await userEvent.click(plans.getByRole('button', { name: 'Record that it ends' }));
    await vi.waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]?.body).not.toHaveProperty('attributes');
    expect(await plans.findByRole('alert')).toHaveTextContent('It was not found');
    // Without a day, nothing is sent.
    await userEvent.clear(plans.getByLabelText('First day it no longer holds'));
    await userEvent.click(plans.getByRole('button', { name: 'Record that it ends' }));
    expect(plans.getByRole('alert')).toHaveTextContent('Answer each question');
    expect(posts()).toHaveLength(2);
  });

  it('forgets why someone went back once the reason it ended changes', async () => {
    const { posts } = show(EVIDENCE, {
      post: () => respond(204, null),
      facts: { money_follows_the_person: [MFP] },
    });
    const mfp = await part('Money Follows the Person');
    await userEvent.selectOptions(await mfp.findByLabelText('Why it ended'), 'reinstitutionalized');
    await userEvent.selectOptions(
      mfp.getByLabelText('Why they went back (optional)'),
      'health_decline',
    );
    await userEvent.selectOptions(mfp.getByLabelText('Why it ended'), 'moved');
    expect(mfp.queryByLabelText('Why they went back (optional)')).toBeNull();
    await userEvent.click(mfp.getByRole('button', { name: 'Record that it ends' }));
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toMatchObject({ attributes: { ended_reason: 'moved' } });
    expect(posts()[0]?.body.attributes).not.toHaveProperty('reinstitutionalized_reason');
  });
});

describe('what the 834 enrollment files need (#51)', () => {
  it('records sex at birth and never shows it back', async () => {
    let answer = () => respond(404, {});
    const { puts } = show(EVIDENCE, { put: () => answer() });
    const box = within(await screen.findByRole('group', { name: 'Sex at birth' }));
    await userEvent.click(box.getByRole('button', { name: 'Record sex at birth' }));
    expect(box.getByRole('alert')).toHaveTextContent('Answer each question');
    expect(puts()).toHaveLength(0);
    await userEvent.selectOptions(box.getByLabelText('Sex assigned at birth'), 'unknown');
    await userEvent.selectOptions(box.getByLabelText('How do you know?'), 'self_attested');
    await userEvent.click(box.getByRole('button', { name: 'Record sex at birth' }));
    expect(await box.findByRole('alert')).toHaveTextContent('It was not found');
    answer = () => respond(204, null);
    await userEvent.selectOptions(box.getByLabelText('Sex assigned at birth'), 'female');
    await userEvent.selectOptions(box.getByLabelText('How do you know?'), 'document');
    await userEvent.click(box.getByRole('button', { name: 'Record sex at birth' }));
    expect(await box.findByRole('status')).toHaveTextContent('Sex at birth is recorded.');
    expect(box.queryByRole('alert')).toBeNull();
    expect(box.getByLabelText('Sex assigned at birth')).toHaveValue('');
    expect(puts()).toEqual([
      {
        url: `/api${PEOPLE}/sex-at-birth`,
        body: { sex_at_birth: 'unknown', source: 'self_attested' },
      },
      { url: `/api${PEOPLE}/sex-at-birth`, body: { sex_at_birth: 'female', source: 'document' } },
    ]);
    cleanup();
    show(WORKER);
    expect(await screen.findByRole('heading', { level: 3, name: 'Addresses' })).toBeVisible();
    expect(screen.queryByRole('group', { name: 'Sex at birth' })).toBeNull();
  });

  it('records a Rhody Health Partners category, with no last day', async () => {
    const category: PersonFact = {
      lineage_id: '00000000-0000-4000-8000-000000000521',
      attributes: { category: 'serious_mental_illness' },
      valid_from: '2026-10-01',
      valid_to: null,
    };
    const { posts, container } = show(EVIDENCE, {
      post: () => respond(201, category),
      facts: { rhp_category: [category] },
    });
    const rhp = await part('Rhody Health Partners category');
    expect(
      await rhp.findByText('Category Severe and persistent mental illness'),
    ).toBeInTheDocument();
    await userEvent.click(rhp.getByRole('button', { name: 'Record the category' }));
    expect(rhp.queryByLabelText(/Last day/)).toBeNull();
    await userEvent.selectOptions(rhp.getByLabelText('Category'), 'intellectual_disability');
    await userEvent.selectOptions(rhp.getByLabelText('How do you know?'), 'caseworker');
    expect(await axeViolations(container)).toEqual([]);
    await click('Record it');
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api${PEOPLE}/facts/rhp_category`,
      body: { attributes: { category: 'intellectual_disability' }, source: 'caseworker' },
    });
    expect(posts()[0]?.body).not.toHaveProperty('valid_to');
  });

  it('says when no plan is set up, and a plan can then not be recorded', async () => {
    const { posts } = show(EVIDENCE, { plans: () => respond(200, { plans: [] }) });
    const plans = await part('Managed care plans');
    await userEvent.click(await plans.findByRole('button', { name: 'Add a plan' }));
    expect(
      await plans.findByText(
        'No managed care plans are set up yet. A policy administrator adds them.',
      ),
    ).toBeInTheDocument();
    expect(plans.queryByLabelText("The State's plan number")).toBeNull();
    await userEvent.selectOptions(plans.getByLabelText('Kind of plan'), 'pace');
    await userEvent.selectOptions(plans.getByLabelText('How do you know?'), 'caseworker');
    await click('Record it');
    expect(plans.getByRole('alert')).toHaveTextContent('Answer each question');
    expect(posts()).toHaveLength(0);
  });

  it('says when the plans could not be loaded', async () => {
    show(EVIDENCE, { plans: () => respond(500, {}) });
    const plans = await part('Managed care plans');
    await userEvent.click(await plans.findByRole('button', { name: 'Add a plan' }));
    expect(await plans.findByRole('alert')).toHaveTextContent('This could not be loaded.');
    expect(plans.queryByLabelText("The State's plan number")).toBeNull();
  });
});
