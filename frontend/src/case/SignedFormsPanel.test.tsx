/** Who signed an application and its renewal forms (docs/architecture/signed-forms.md). */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { SsiApplication } from '../lib/ssiApplications';
import type { SignedForm, SignedForms } from '../lib/signedForms';
import { RECORDER } from '../test/answers';
import { APPLICATION, uuid } from '../test/decisions';
import { NOBODY_SIGNED, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import { COUPLE, MSP_APPLICATION, MSP_APPLICATION_ID, ROSA, TOMAS } from '../test/ssi';

const PATH = `/msp/applications/${MSP_APPLICATION_ID}`;
const URL = `/v1/signed-forms/${MSP_APPLICATION_ID}`;
const SIGNED: SignedForm = {
  id: uuid(701),
  person_id: ROSA,
  form: 'application',
  month: null,
  received_on: null,
  signed_as: 'applicant',
  name: 'Rosa Prueba',
  method: 'handwritten',
  signed_on: '2026-11-03',
  named: null,
};

const REP: SignedForms['representatives'][number] = {
  name: 'Rowan Example',
  forms: ['application', 'renewal'],
};

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

async function open(
  signed: SignedForms,
  {
    post = () => respond(201, { ...NOBODY_SIGNED, forms: [SIGNED] }),
    permissions = RECORDER,
    application = MSP_APPLICATION as SsiApplication,
    query = '',
  } = {},
) {
  const stubbed = stubApi({
    permissions,
    post,
    get: {
      [`/v1${PATH}`]: () => respond(200, application),
      [`/v1${PATH}/determinations`]: () => respond(200, []),
      [`/v1${PATH}/answers`]: () => respond(200, { people: [], figures_reported: true }),
      [URL]: () => respond(200, signed),
    },
  });
  const rendered = renderApp(`${PATH}${query}`);
  const region = await screen.findByRole('region', { name: 'Signatures' });
  await within(region).findByRole('status');
  return { ...stubbed, ...rendered, panel: within(region) };
}
const record = () => userEvent.click(screen.getByRole('button', { name: 'Record the signature' }));

describe('signatures on a decide page', () => {
  it('says that one is missing, and records it', async () => {
    const { panel, posts, container } = await open(NOBODY_SIGNED);
    expect(panel.getByText(/^No signature is on record.*435.907\(f\)/)).toBeInTheDocument();
    await userEvent.click(panel.getByLabelText('The application'));
    await userEvent.selectOptions(panel.getByLabelText('Who signed?'), 'applicant');
    expect(panel.getByLabelText(/^Name of the person/)).toHaveValue('Rosa Prueba');
    await userEvent.click(panel.getByLabelText('By telephone, recorded'));
    await userEvent.type(panel.getByLabelText('Date signed'), '2026-11-03');
    expect(await axeViolations(container)).toEqual([]);
    await record();
    expect(await panel.findByText('Recorded.')).toBeInTheDocument();
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api${URL}`,
        body: {
          form: 'application',
          signed_as: 'applicant',
          name: 'Rosa Prueba',
          method: 'telephone',
          signed_on: '2026-11-03',
        },
      }),
    ]);
    expect(panel.queryByText(/^No signature is on record/)).toBeNull();
    expect(panel.getByText(/Rosa Prueba signed on November 3, 2026/)).toBeInTheDocument();
    // Signed once: only a renewal form can be added now.
    expect(panel.queryByLabelText('The application')).toBeNull();
  });

  it('records a renewal form of the month being decided, and the day it came', async () => {
    const { panel, posts } = await open(
      { ...NOBODY_SIGNED, forms: [SIGNED], representatives: [REP] },
      { application: COUPLE, query: '?month=2027-11-01' },
    );
    expect(panel.getByLabelText(/^Which month/)).toHaveValue('2027-11-01');
    await userEvent.selectOptions(panel.getByLabelText(/^Whose renewal/), TOMAS);
    await userEvent.selectOptions(panel.getByLabelText('Who signed?'), 'representative');
    expect(panel.getByLabelText(/^Name of the person/)).toHaveValue('Rowan Example');
    await userEvent.click(panel.getByLabelText('By hand, on paper or a copy of it'));
    await userEvent.type(panel.getByLabelText('Date signed'), '2026-12-01');
    await userEvent.type(panel.getByLabelText('The day the form came'), '2026-12-02');
    await record();
    await panel.findByText('Recorded.');
    expect(posts()[0]?.body).toEqual({
      form: 'renewal',
      month: '2027-11-01',
      received_on: '2026-12-02',
      person_id: TOMAS,
      signed_as: 'representative',
      name: 'Rowan Example',
      method: 'handwritten',
      signed_on: '2026-12-01',
    });
  });

  it('sends nothing until it is complete, and keeps a name that was typed', async () => {
    const { panel, posts } = await open(NOBODY_SIGNED);
    await record();
    expect(panel.getByRole('radiogroup', { name: 'What was signed?' })).toBeInvalid();
    await userEvent.click(panel.getByLabelText('A renewal form'));
    await userEvent.selectOptions(panel.getByLabelText('Who signed?'), 'household_member');
    await record();
    for (const field of [/^Name of the person/, /^Which month/, 'The day the form came'])
      expect(panel.getByLabelText(field)).toBeInvalid();
    await userEvent.type(panel.getByLabelText('Date signed'), '2100-01-01');
    await userEvent.type(panel.getByLabelText('The day the form came'), '2100-01-01');
    await userEvent.type(panel.getByLabelText(/^Name of the person/), 'Luz Prueba');
    await userEvent.selectOptions(panel.getByLabelText('Who signed?'), 'applicant');
    expect(panel.getByLabelText(/^Name of the person/)).toHaveValue('Luz Prueba');
    await record();
    expect(panel.getByLabelText('Date signed')).toBeInvalid();
    expect(panel.getByLabelText('The day the form came')).toBeInvalid();
    expect(posts()).toEqual([]);
  });

  it('warns when nobody had named the representative, and takes back an error', async () => {
    const by = { signed_as: 'representative', name: 'Rowan Example', named: false } as const;
    const renewal = { form: 'renewal', month: '2027-11-01', received_on: '2026-12-02' } as const;
    const { panel, posts } = await open(
      {
        ...NOBODY_SIGNED,
        forms: [
          { ...SIGNED, ...by },
          { ...SIGNED, ...renewal, id: uuid(702) },
        ],
      },
      { post: () => respond(200, NOBODY_SIGNED) },
    );
    expect(panel.getByText(/having named Rowan Example/)).toBeInTheDocument();
    expect(panel.getByRole('link', { name: /^Authorized representatives/ })).toHaveAttribute(
      'href',
      `/people/${ROSA}`,
    );
    expect(panel.getByText(/It came on December 2, 2026/)).toBeInTheDocument();
    await userEvent.click(
      panel.getByRole('button', {
        name: 'Recorded in error: Renewal form for November 2027, Rosa Prueba',
      }),
    );
    expect(await panel.findByText(/^No signature is on record/)).toBeInTheDocument();
    expect(posts()[0]?.url).toBe(`/api${URL}/${uuid(702)}/retraction`);
  });

  it('shows who signed online, and lets only who records evidence add one', async () => {
    const { panel } = await open(
      {
        ...NOBODY_SIGNED,
        online: {
          signed_as: 'representative',
          name: 'Rowan Example',
          signed_at: '2026-11-04T15:00:00Z',
        },
        forms: [{ ...SIGNED, form: 'renewal', month: '2027-11-01', received_on: '2026-12-02' }],
      },
      { permissions: WORKER },
    );
    expect(
      panel.getByText(/Rowan Example signed online, .*\(An authorized representative\)/),
    ).toBeInTheDocument();
    expect(panel.queryByRole('button')).toBeNull();
    expect(panel.queryByText(/^No signature is on record/)).toBeNull();
  });

  it('says why it was refused', async () => {
    const detail = [{ type: 'already_signed', loc: ['body', 'form'], msg: 'English' }];
    const { panel } = await open(NOBODY_SIGNED, { post: () => respond(409, { detail }) });
    await userEvent.click(panel.getByLabelText('The application'));
    await userEvent.selectOptions(panel.getByLabelText('Who signed?'), 'applicant');
    await userEvent.click(panel.getByLabelText('Electronically'));
    await userEvent.type(panel.getByLabelText('Date signed'), '2026-11-03');
    await record();
    expect(await panel.findByRole('alert')).toHaveTextContent('A signature is on record already');
  });

  it('for SNAP, says it is needed to approve, and has no renewal form', async () => {
    const path = `/snap/applications/${APPLICATION.application_id}`;
    stubApi({
      permissions: RECORDER,
      get: {
        [`/v1${path}`]: () => respond(200, APPLICATION),
        [`/v1${path}/determinations`]: () => respond(200, []),
      },
    });
    renderApp(path);
    expect(await screen.findByText(/SNAP can't be approved without one/)).toBeInTheDocument();
    expect(screen.queryByLabelText('A renewal form')).toBeNull();
    const signers = within(screen.getByLabelText('Who signed?')).getAllByRole('option');
    expect(signers.map((o) => (o as HTMLOptionElement).value)).toEqual([
      '',
      'applicant',
      'household_member',
      'representative',
    ]);
  });

  it('is in Spanish', async () => {
    await i18n.changeLanguage('es');
    stubApi({
      permissions: RECORDER,
      get: { [`/v1${PATH}`]: () => respond(200, MSP_APPLICATION) },
    });
    renderApp(PATH);
    expect(await screen.findByRole('button', { name: 'Registrar la firma' })).toBeInTheDocument();
  });
});
