/** Answers recorded on a long-term care application after it was filed
 * (docs/architecture/ltss-application.md#answers-after-filing). */
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { LtssAnswers } from '../lib/ssiApplications';
import { RECORDER } from '../test/answers';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import { LTSS_APPLICATION, LTSS_APPLICATION_ID, ROSA, TOMAS } from '../test/ssi';

const PATH = `/ltss/applications/${LTSS_APPLICATION_ID}`;
const API = `/v1${PATH}`;
const GIFT = '00000000-0000-4000-8000-0000000004f1';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

/** Filed online with everything a person might not know left open. */
const OPEN: LtssAnswers = {
  application_id: LTSS_APPLICATION_ID,
  applicant: ROSA,
  spouse: 'at_home',
  people: [
    { person_id: ROSA, ref: 'p1' },
    { person_id: TOMAS, ref: 'p2' },
  ],
  setting: 'nursing_facility',
  level_of_care: null,
  level_verified: false,
  part_a: null,
  part_b: null,
  medical_expenses: null,
  transfers: null,
  share_answered: false,
};
const KNOWN: LtssAnswers = {
  ...OPEN,
  level_of_care: 'highest',
  level_verified: true,
  part_a: 'premium_free',
  part_b: true,
  medical_expenses: '120.00',
  transfers: [
    {
      ...{ id: GIFT, by: TOMAS, transferred_on: '2025-03-10', equity_value: '30000.00' },
      exemption: null,
      exemption_verified: false,
    },
  ],
  share_answered: true,
};

async function open(answers: LtssAnswers, post = () => respond(200, KNOWN), who = RECORDER) {
  const stubbed = stubApi({
    permissions: who,
    post,
    get: {
      [API]: () => respond(200, LTSS_APPLICATION),
      [`${API}/determinations`]: () => respond(200, []),
      [`${API}/answers`]: () => respond(200, answers),
    },
  });
  const rendered = renderApp(PATH);
  await screen.findByText(/Tomás Prueba, spouse, not applying/);
  return { ...stubbed, ...rendered };
}
const panel = async () => {
  const region = await screen.findByRole('region', { name: 'Answers after filing' });
  await waitFor(() => expect(within(region).getByRole('button', { name: /Record/ })).toBeVisible());
  return within(region);
};
const definition = (term: string) =>
  screen.getByText(term, { selector: 'dt' }).nextElementSibling?.textContent;

describe('answers on a long-term care application', () => {
  it('are only for who records evidence', async () => {
    const { reads } = await open(OPEN, undefined, WORKER);
    expect(screen.queryByRole('region', { name: 'Answers after filing' })).toBeNull();
    expect(reads()).not.toContain(`/api${API}/answers`);
  });

  it('records the assessment, and what was left open', async () => {
    const { posts, container } = await open(OPEN);
    const p = await panel();
    expect(definition('Level of care found')).toBe('No answer yet');
    expect(definition('Given away or sold for less than its worth')).toBe('No answer yet');
    await userEvent.selectOptions(p.getByLabelText('Level of care found'), 'highest');
    await userEvent.type(p.getByLabelText('Date of the assessment'), '2026-11-20');
    await userEvent.selectOptions(p.getByLabelText(/Medicare Part A/), 'premium_free');
    await userEvent.selectOptions(p.getByLabelText(/Medicare Part B/), 'yes');
    await userEvent.type(p.getByLabelText('Medical expenses a month'), '$120');
    await userEvent.selectOptions(p.getByLabelText(/^Was anything given away/), 'yes');
    await userEvent.selectOptions(p.getByLabelText('Who gave it away or sold it?'), 'Tomás Prueba');
    await userEvent.type(p.getByLabelText('Date'), '2025-03-10');
    await userEvent.type(p.getByLabelText('What it was worth'), '30000');
    await userEvent.click(p.getByRole('button', { name: 'Add a transfer' }));
    await userEvent.click(p.getByRole('button', { name: 'Remove Transfer 2' }));
    const share = p.getByRole('radiogroup', { name: /patient share needs now/ });
    await userEvent.click(within(share).getByLabelText('Yes'));
    for (const question of [/section 1619\(b\)/, /dependent family/])
      await userEvent.click(
        within(p.getByRole('radiogroup', { name: question })).getByLabelText('No'),
      );
    await userEvent.type(p.getByLabelText('Name of the facility'), 'Synthetic Manor');
    await userEvent.type(p.getByLabelText('Date admitted'), '2026-10-01');
    await userEvent.click(p.getByRole('button', { name: 'Add an expense' }));
    await userEvent.selectOptions(p.getByLabelText('Whose cost is it?'), 'Tomás Prueba');
    await userEvent.selectOptions(p.getByLabelText('Type of cost'), 'rent');
    await userEvent.type(p.getByLabelText('Amount a month'), '1100');
    await userEvent.selectOptions(p.getByLabelText('How do you know?'), 'document');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(p.getByRole('button', { name: 'Record the answers' }));
    expect(await p.findByRole('status')).toHaveTextContent('Decide again to use it');
    expect(posts()[0]).toMatchObject({
      url: `/api${API}/answers`,
      body: {
        level_of_care: { level: 'highest', assessed_by: 'eohhs', assessed_on: '2026-11-20' },
        part_a: 'premium_free',
        part_b: true,
        medical_expenses: '120',
        transfers: [{ by: 'p2', transferred_on: '2025-03-10', equity_value: '30000' }],
        share: {
          facility: { name: 'Synthetic Manor', admitted_on: '2026-10-01' },
          expenses: [{ person: 'p2', type: 'rent', amount: '1100' }],
        },
        proof: 'document',
      },
    });
    expect(posts()[0]?.body).not.toHaveProperty('setting');
    expect(definition('Level of care found')).toBe('Highest. Verified');
    expect(definition('Medical expenses a month')).toBe('$120');
    expect(definition('Given away or sold for less than its worth')).toBe(
      'Tomás Prueba, March 10, 2025, $30,000',
    );
    // What is on record can't be answered again.
    expect(p.queryByLabelText('Medical expenses a month')).toBeNull();
  }, 60_000);

  it('records why a transfer causes no penalty, and takes it back', async () => {
    const [gift] = KNOWN.transfers as [NonNullable<LtssAnswers['transfers']>[number]];
    const exempt = {
      ...KNOWN,
      transfers: [{ ...gift, exemption: 'to_spouse', exemption_verified: true }],
    };
    const { posts } = await open(KNOWN, () => respond(200, exempt));
    const p = await panel();
    const reason = () => p.getByLabelText(/causes no penalty$/);
    expect(within(reason()).queryByRole('option', { name: /No reason holds/ })).toBeNull();
    const save = async (choice: string) => {
      await userEvent.selectOptions(reason(), choice);
      await userEvent.selectOptions(p.getByLabelText('How do you know?'), 'document');
      await userEvent.click(p.getByRole('button', { name: 'Record the answers' }));
    };
    await save('to_spouse');
    expect(await p.findByText(/^On record: To the spouse/)).toBeInTheDocument();
    await save('none');
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts().map((sent) => sent.body.exemptions)).toEqual([
      [{ transfer: GIFT, exemption: 'to_spouse' }],
      [{ transfer: GIFT, exemption: null }],
    ]);
  });

  it('says when the reason the applicant gave still needs a document', async () => {
    const [gift] = KNOWN.transfers as [NonNullable<LtssAnswers['transfers']>[number]];
    await open({ ...KNOWN, transfers: [{ ...gift, exemption: 'to_spouse' }] });
    const p = await panel();
    expect(p.getByText(/^The applicant says: To the spouse.*needs a document/)).toBeVisible();
  });

  it('says that nothing was given away', async () => {
    const { posts } = await open(OPEN, () => respond(200, { ...OPEN, transfers: [] }));
    const p = await panel();
    await userEvent.selectOptions(p.getByLabelText(/^Was anything given away/), 'no');
    await userEvent.selectOptions(p.getByLabelText('How do you know?'), 'self_attested');
    await userEvent.click(p.getByRole('button', { name: 'Record the answers' }));
    await p.findByRole('status');
    expect(posts()[0]?.body).toEqual({ transfers: [], proof: 'self_attested' });
    expect(definition('Given away or sold for less than its worth')).toBe('Nothing');
  });

  it('sends nothing until it is complete, and says what was refused', async () => {
    const refused = [{ type: 'answer_needed', loc: ['body', 'share'], msg: 'Answer the share' }];
    const { posts } = await open(
      { ...KNOWN, spouse: null, people: [{ person_id: ROSA, ref: 'p1' }], level_verified: false },
      () => respond(409, { detail: refused }),
    );
    const p = await panel();
    expect(definition('Level of care found')).toMatch(/^Highest\. Not verified yet/);
    const save = () => userEvent.click(p.getByRole('button', { name: 'Record the answers' }));
    await save();
    expect(p.getByRole('alert')).toHaveTextContent('answer at least one question');
    await userEvent.selectOptions(p.getByLabelText('How do you know?'), 'document');
    await userEvent.selectOptions(p.getByLabelText(/^Was anything else/), 'yes');
    await userEvent.click(p.getByRole('button', { name: 'Remove Transfer 1' }));
    await save();
    expect(p.getByLabelText(/^Was anything else/)).toHaveAttribute('aria-invalid', 'true');
    expect(posts()).toEqual([]);
    await userEvent.selectOptions(p.getByLabelText(/^Was anything else/), '');
    await userEvent.selectOptions(
      p.getByLabelText('Where will the applicant get care?'),
      'icf_idd',
    );
    await save();
    expect(await p.findByText(/answer the patient share questions again too/)).toBeInTheDocument();
  });

  it('is in Spanish', async () => {
    await i18n.changeLanguage('es');
    stubApi({
      permissions: RECORDER,
      get: {
        [API]: () => respond(200, LTSS_APPLICATION),
        [`${API}/answers`]: () => respond(200, KNOWN),
      },
    });
    renderApp(PATH);
    expect(
      await screen.findByRole('button', { name: 'Registrar las respuestas' }),
    ).toBeInTheDocument();
  });
});
