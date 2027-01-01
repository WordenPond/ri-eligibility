/** Authorized representatives on a person's case view (#42). Made-up names only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { StaffCase } from '../lib/people';
import type { Representative } from '../lib/representatives';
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

const CASE: StaffCase = {
  death: null,
  medicare_number: null,
  renewals: [],
  person_id: ROSA,
  given_name: 'Rosa',
  family_name: 'Prueba',
  applications: [],
  coverage: [],
  determinations: [],
};
const ROWAN: Representative = {
  lineage_id: '00000000-0000-4000-8000-000000000421',
  program: 'medicaid',
  name: 'Rowan Example',
  organization: 'Synthetic Legal Aid',
  basis: 'power_of_attorney',
  signed_on: '2026-10-01',
  notices: true,
  all_matters: true,
  renewals: false,
  sign_application: false,
  valid_from: '2026-10-01',
  valid_to: null,
};
const SKY: Representative = {
  lineage_id: '00000000-0000-4000-8000-000000000422',
  program: 'snap',
  name: 'Sky Example',
  basis: 'designation',
  signed_on: '2026-09-01',
  for_benefits: true,
  valid_from: '2026-09-01',
  valid_to: '2026-11-01',
};
const URL = `/v1/people/${ROSA}/representatives`;
const EVIDENCE = [...WORKER, 'evidence:record'];

function show(
  permissions = EVIDENCE,
  post: (url: string) => Promise<unknown> = () => respond(201, ROWAN),
  list = () => respond(200, { representatives: [ROWAN, SKY] }),
) {
  const api = stubApi({
    permissions,
    post,
    get: {
      [`/v1/people/${ROSA}`]: () => respond(200, CASE),
      [`/v1/people/${ROSA}/history`]: () => respond(200, { records: [] }),
      [URL]: list,
    },
  });
  return { ...api, ...renderApp(`/people/${ROSA}`) };
}

const section = async () =>
  within(
    (await screen.findByRole('heading', { level: 2, name: 'Authorized representatives' })).closest(
      'section',
    ) as HTMLElement,
  );

describe('authorized representatives', () => {
  it('lists who acts for the person, and what they may do', async () => {
    const { container } = show();
    const reps = await section();
    expect(
      await reps.findByText(
        /Rowan Example, Synthetic Legal Aid, for Medicaid \(Power of attorney\)\. From October 1, 2026\./,
      ),
    ).toBeInTheDocument();
    expect(reps.getByText('Get copies of notices; Act in all other matters')).toBeInTheDocument();
    expect(
      reps.getByText(/Sky Example, for SNAP .* From September 1, 2026 through October 31, 2026\./),
    ).toBeInTheDocument();
    // Only one still in force can be ended.
    expect(reps.getAllByRole('button', { name: 'Record that it ends' })).toHaveLength(1);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('records one, and says what the law does not allow', async () => {
    let refused = true;
    const { posts, container } = show(EVIDENCE, () =>
      refused
        ? respond(422, {
            detail: [
              {
                type: 'confidentiality_not_affirmed',
                loc: ['body', 'confidentiality_affirmed'],
                msg: 'x',
              },
            ],
          })
        : respond(201, ROWAN),
    );
    const reps = await section();
    await userEvent.click(await reps.findByRole('button', { name: 'Add a representative' }));
    await click('Record the representative');
    expect(reps.getByRole('alert')).toHaveTextContent('Answer each question');
    await userEvent.selectOptions(reps.getByLabelText('For which program?'), 'medicaid');
    await userEvent.type(reps.getByLabelText("Representative's name"), 'Rowan Example');
    await userEvent.type(reps.getByLabelText('Organization, if any'), 'Synthetic Legal Aid');
    await userEvent.selectOptions(reps.getByLabelText('Why they may act'), 'power_of_attorney');
    await userEvent.type(reps.getByLabelText('Date signed or shown'), '2026-10-01');
    await userEvent.click(reps.getByLabelText('Get copies of notices'));
    await userEvent.click(reps.getByLabelText(/They are a provider/));
    await userEvent.type(reps.getByLabelText('Street address'), '1 Example Way');
    await userEvent.type(reps.getByLabelText('City'), 'Providence');
    await userEvent.type(reps.getByLabelText('State'), 'ri');
    await userEvent.type(reps.getByLabelText('ZIP code'), '02903');
    await userEvent.selectOptions(reps.getByLabelText('How do you know?'), 'document');
    expect(await axeViolations(container)).toEqual([]);
    await click('Record the representative');
    expect(await reps.findByRole('alert')).toHaveTextContent(/affirm they will keep information/);
    refused = false;
    await userEvent.click(reps.getByLabelText(/affirmed they will keep information/));
    await click('Record the representative');
    await vi.waitFor(() => expect(reps.queryByLabelText('How do you know?')).toBeNull());
    expect(posts().at(-1)).toMatchObject({
      url: `/api${URL}`,
      body: {
        program: 'medicaid',
        name: 'Rowan Example',
        organization: 'Synthetic Legal Aid',
        address: { line1: '1 Example Way', city: 'Providence', state: 'RI', zip5: '02903' },
        basis: 'power_of_attorney',
        signed_on: '2026-10-01',
        source: 'document',
        notices: true,
        renewals: false,
        provider_or_staff: true,
        confidentiality_affirmed: true,
      },
    });
    expect(posts().at(-1)?.body).not.toHaveProperty('for_benefits');
  });

  it('records a SNAP one with only its own boxes, and ends one', async () => {
    const { posts } = show(EVIDENCE, (url) =>
      url.endsWith('/end') ? respond(204, null) : respond(201, SKY),
    );
    const reps = await section();
    await userEvent.click(await reps.findByRole('button', { name: 'Add a representative' }));
    await userEvent.selectOptions(reps.getByLabelText('For which program?'), 'snap');
    expect(reps.queryByLabelText(/They are a provider/)).toBeNull();
    await userEvent.type(reps.getByLabelText("Representative's name"), 'Sky Example');
    await userEvent.selectOptions(reps.getByLabelText('Why they may act'), 'designation');
    await userEvent.type(reps.getByLabelText('Date signed or shown'), '2026-09-01');
    await userEvent.click(reps.getByLabelText('Get benefits for the household'));
    await userEvent.click(reps.getByLabelText(/work for the agency/));
    await userEvent.click(reps.getByLabelText(/official approved in writing/));
    await userEvent.selectOptions(reps.getByLabelText('How do you know?'), 'self_attested');
    await click('Record the representative');
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toEqual({
      program: 'snap',
      name: 'Sky Example',
      basis: 'designation',
      signed_on: '2026-09-01',
      source: 'self_attested',
      for_application: false,
      for_benefits: true,
      agency_employee_or_retailer: true,
      written_approval: true,
      disqualified_for_fraud: false,
    });
    const end = reps.getByLabelText('First day Rowan Example no longer acts for them');
    await userEvent.clear(end);
    await userEvent.type(end, '2026-12-01');
    await click('Record that it ends');
    // Nothing is sent until it is confirmed.
    expect(posts()).toHaveLength(1);
    await click('Yes: Record that it ends');
    await vi.waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]).toMatchObject({
      url: `/api${URL}/${ROWAN.lineage_id}/end`,
      body: { ended_on: '2026-12-01' },
    });
  });

  it('says why ending one failed', async () => {
    show(EVIDENCE, () => respond(404, { detail: 'not found' }));
    const reps = await section();
    await userEvent.click(await reps.findByRole('button', { name: 'Record that it ends' }));
    await userEvent.click(reps.getByRole('button', { name: 'Yes: Record that it ends' }));
    expect(await reps.findByRole('alert')).toHaveTextContent('It was not found');
  });

  it('is only listed for someone who may not record evidence, and not shown without person:read', async () => {
    show(WORKER);
    const reps = await section();
    expect(await reps.findByText(/Rowan Example/)).toBeInTheDocument();
    expect(reps.queryByRole('button')).toBeNull();
    cleanup();
    show(['determination:read']);
    expect(await screen.findByText('Rosa Prueba')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Authorized representatives' })).toBeNull();
  });

  it('says when none are recorded, or the list could not be read', async () => {
    show(EVIDENCE, undefined, () => respond(200, { representatives: [] }));
    expect(
      await (await section()).findByText('Nobody is recorded as acting for them.'),
    ).toBeInTheDocument();
    cleanup();
    show(EVIDENCE, undefined, () => respond(500, {}));
    expect(
      await (await section()).findByText('The representatives could not be loaded.'),
    ).toBeInTheDocument();
  });
});
