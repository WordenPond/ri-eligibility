/** Answers recorded on a Medicare Savings Program application after it was filed
 * (docs/architecture/msp-application.md#answers-after-filing). */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { MspAnswers } from '../lib/ssiApplications';
import { RECORDER } from '../test/answers';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { MSP_APPLICATION, MSP_APPLICATION_ID, ROSA, TOMAS } from '../test/ssi';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/msp/applications/${MSP_APPLICATION_ID}`;
const API = `/v1${PATH}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const open = { part_a: null, part_b: null, part_b_immunosuppressive_only: null };
/** Rosa applies and has said nothing about Medicare; Tomás has Part A and Part B on record. */
const ON_RECORD: MspAnswers = {
  application_id: MSP_APPLICATION_ID,
  figures_reported: true,
  people: [
    { person_id: ROSA, ref: 'applicant', applying: true, ...open, may_buy_part_a_after_work: null },
    {
      person_id: TOMAS,
      ref: 'spouse',
      applying: false,
      part_a: 'premium_free',
      part_b: true,
      part_b_immunosuppressive_only: false,
      may_buy_part_a_after_work: null,
    },
  ],
};

function stub({
  answers = ON_RECORD,
  post = () => respond(200, ON_RECORD),
  permissions = RECORDER,
}: {
  answers?: MspAnswers;
  post?: () => Promise<unknown>;
  permissions?: string[];
} = {}) {
  return stubApi({
    permissions,
    post,
    get: {
      [API]: () => respond(200, MSP_APPLICATION),
      [`${API}/determinations`]: () => respond(200, []),
      [`${API}/answers`]: () => respond(200, answers),
    },
  });
}

const rosa = async () =>
  (await screen.findByRole('heading', { level: 3, name: 'Rosa Prueba' }))
    .parentElement as HTMLElement;

describe('answers after filing an MSP application', () => {
  it('is not shown, nor read, without permission to record evidence', async () => {
    const { reads } = stub({ permissions: WORKER });
    renderApp(PATH);
    await screen.findByText('Rosa Prueba (applicant)');
    expect(screen.queryByRole('heading', { name: 'Answers after filing' })).toBeNull();
    expect(reads()).not.toContain(`/api${API}/answers`);
  });

  it('shows what is on record and records only the answers given, with their proof', async () => {
    const after: MspAnswers = {
      ...ON_RECORD,
      people: ON_RECORD.people.map((p) =>
        p.person_id === ROSA ? { ...p, part_a: 'none', may_buy_part_a_after_work: false } : p,
      ),
    };
    const { posts } = stub({ post: () => respond(200, after) });
    const { container } = renderApp(PATH);
    const form = await rosa();
    const tomas = screen.getByRole('heading', { level: 3, name: 'Tomás Prueba' })
      .parentElement as HTMLElement;
    expect(within(tomas).getAllByRole('definition')[0]).toHaveTextContent(
      'Yes, without paying a premium',
    );
    // Asked only of someone without Part A.
    expect(within(form).queryByLabelText(/buy Part A after/)).toBeNull();
    await userEvent.selectOptions(within(form).getByLabelText(/Medicare Part A/), 'none');
    await userEvent.selectOptions(within(form).getByLabelText(/buy Part A after/), 'no');
    const save = within(form).getByRole('button', { name: /Rosa Prueba/ });
    await userEvent.click(save);
    expect(within(form).getByRole('alert')).toHaveTextContent('how you know');
    expect(posts()).toEqual([]);

    await userEvent.selectOptions(within(form).getByLabelText('How do you know?'), 'document');
    await userEvent.click(save);
    expect(await within(form).findByRole('status')).toHaveTextContent('Decide again');
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api${API}/people/${ROSA}/medicare`,
        body: { proof: 'document', part_a: 'none', may_buy_part_a_after_work: false },
      }),
    ]);
    // What is on record now: Part A "No", and not able to buy it.
    const [partA, , , mayBuy] = within(form).getAllByRole('definition');
    expect([partA?.textContent, mayBuy?.textContent]).toEqual(['No', 'No']);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says why an answer was refused', async () => {
    const refused = { detail: [{ type: 'on_record', loc: ['body', 'part_b'], msg: 'x' }] };
    stub({ post: () => respond(409, refused) });
    renderApp(PATH);
    const tomas = (await screen.findByRole('heading', { level: 3, name: 'Tomás Prueba' }))
      .parentElement as HTMLElement;
    await userEvent.selectOptions(within(tomas).getByLabelText(/Medicare Part B/), 'no');
    await userEvent.selectOptions(within(tomas).getByLabelText('How do you know?'), 'cms_data');
    await userEvent.click(within(tomas).getByRole('button', { name: /Tomás Prueba/ }));
    expect(await within(tomas).findByRole('alert')).toHaveTextContent(
      'That contradicts a Medicare record on file',
    );
  });

  it('records the income and resources of a lead that came without them', async () => {
    const lead = { ...ON_RECORD, figures_reported: false };
    const { posts } = stub({ answers: lead, post: () => respond(200, ON_RECORD) });
    const { container } = renderApp(PATH);
    const section = (await screen.findByRole('group', { name: 'Income and resources' }))
      .parentElement as HTMLElement;
    const record = within(section).getByRole('button', { name: 'Record the income and resources' });
    await userEvent.click(within(section).getByRole('button', { name: 'Add income' }));
    await userEvent.click(record);
    expect(within(section).getByRole('alert')).toHaveTextContent('Fill in every row');

    await userEvent.selectOptions(screen.getByLabelText('Who receives it?'), 'applicant');
    await userEvent.selectOptions(screen.getByLabelText('Type of income'), 'social_security');
    await userEvent.selectOptions(screen.getByLabelText('How often is it received?'), 'monthly');
    await userEvent.type(screen.getByLabelText(/Amount each time/), '1,100');
    await userEvent.click(within(section).getByRole('button', { name: 'Add a resource' }));
    await userEvent.selectOptions(screen.getByLabelText('Who owns it?'), 'both');
    await userEvent.selectOptions(screen.getByLabelText('Type of resource'), 'savings');
    await userEvent.type(screen.getByLabelText(/Value today/), '2000');
    await userEvent.selectOptions(
      screen.getByLabelText('How do you know?', { selector: '#figures-proof' }),
      'self_attested',
    );
    await userEvent.click(record);
    // The answers read back have the figures, so the form goes away.
    expect(await screen.findByText(/income and resources are recorded/)).toHaveAttribute(
      'role',
      'status',
    );
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api${API}/figures`,
        body: {
          income: [
            {
              person: 'applicant',
              type: 'social_security',
              amount: '1100',
              frequency: 'monthly',
            },
          ],
          resources: [{ owners: ['applicant', 'spouse'], type: 'savings', value: '2000' }],
          proof: 'self_attested',
        },
      }),
    ]);
    expect(screen.queryByRole('group', { name: 'Income and resources' })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when the answers on record could not be read', async () => {
    stubApi({
      permissions: RECORDER,
      get: {
        [API]: () => respond(200, MSP_APPLICATION),
        [`${API}/determinations`]: () => respond(200, []),
        [`${API}/answers`]: () => respond(500, {}),
      },
    });
    renderApp(PATH);
    expect(await screen.findByText(/answers on record could not be loaded/)).toBeInTheDocument();
  });

  it('asks about Part B for drugs alone only of someone with Part B, and rows can be removed', async () => {
    const { posts } = stub({ answers: { ...ON_RECORD, figures_reported: false } });
    renderApp(PATH);
    const tomas = (await screen.findByRole('heading', { level: 3, name: 'Tomás Prueba' }))
      .parentElement as HTMLElement;
    const section = screen.getByRole('group', { name: 'Income and resources' });
    for (const [add, row] of [
      ['Add income', 'Income 1'],
      ['Add a resource', 'Resource 1'],
    ] as const) {
      await userEvent.click(within(section).getByRole('button', { name: add }));
      await userEvent.click(within(section).getByRole('button', { name: `Remove ${row}` }));
      expect(within(section).queryByRole('heading', { name: row })).toBeNull();
    }

    await userEvent.selectOptions(within(tomas).getByLabelText(/immunosuppressive/), 'yes');
    await userEvent.selectOptions(within(tomas).getByLabelText('How do you know?'), 'document');
    await userEvent.click(within(tomas).getByRole('button', { name: /Tomás Prueba/ }));
    expect(posts()[0]?.body).toEqual({ proof: 'document', part_b_immunosuppressive_only: true });
  });

  it('reads the answers in Spanish too', async () => {
    stub();
    await i18n.changeLanguage('es');
    renderApp(PATH);
    expect(
      await screen.findByRole('heading', { name: 'Respuestas después de presentar la solicitud' }),
    ).toBeInTheDocument();
  });
});
