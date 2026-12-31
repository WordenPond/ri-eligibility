/** What was asked for to decide an EAD or LTSS application, and the day it came (#366). */
import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { InformationRequest } from '../lib/informationRequests';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import { COUPLE, MSP_APPLICATION, MSP_APPLICATION_ID, ROSA, TOMAS } from '../test/ssi';

const REQUESTS = `/v1/medicaid/applications/${MSP_APPLICATION_ID}/requests`;
const WAITING: InformationRequest = {
  id: 'r1',
  person_id: null,
  item: 'resources',
  asked_on: '2026-11-10',
  received_on: null,
};

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

function open({
  kind = 'ead',
  requests = [] as InformationRequest[],
  post = () => respond(201, { requests: [] }),
  application = MSP_APPLICATION,
  permissions = [...WORKER, 'evidence:record'],
} = {}) {
  const path = `/${kind}/applications/${MSP_APPLICATION_ID}`;
  const stubbed = stubApi({
    permissions,
    post,
    get: {
      [`/v1${path}`]: () => respond(200, application),
      [`/v1${path}/determinations`]: () => respond(200, []),
      [`/v1${path}/answers`]: () => respond(200, { people: [], figures_reported: true }),
      [REQUESTS]: () => respond(200, { requests }),
      [REQUESTS.replace('requests', 'delays')]: () =>
        respond(200, { deadline: 'medicaid_application', reasons: [], delays: [] }),
    },
  });
  return { ...stubbed, ...renderApp(path) };
}

const press = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }));

describe('what was asked for', () => {
  it.each(['ead', 'ltss'])('is recorded on an application (%s), and then shown', async (kind) => {
    const { posts, container } = open({
      kind,
      post: () => respond(201, { requests: [WAITING] }),
    });
    const item = await screen.findByLabelText('What was asked for');
    expect(screen.getByText(/^Nothing recorded\./)).toBeInTheDocument();
    await userEvent.selectOptions(item, 'resources');
    await userEvent.type(screen.getByLabelText('The day it was asked for'), '2026-11-10');
    await press('Record the request');
    expect(
      await screen.findByText(/asked for on November 10, 2026, not received yet/),
    ).toBeInTheDocument();
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api${REQUESTS}`,
        body: { item: 'resources', asked_on: '2026-11-10' },
      }),
    ]);
    expect(screen.getByText('Recorded.')).toBeInTheDocument();
    expect(item).toHaveValue('');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('can concern one of the people applying, and have come already', async () => {
    const came = { ...WAITING, person_id: TOMAS, received_on: '2026-11-20' };
    const { posts } = open({ application: COUPLE, requests: [came] });
    await userEvent.selectOptions(await screen.findByLabelText('What was asked for'), 'health');
    expect(
      screen.getByText(
        /\(Tomás Prueba\): asked for on November 10, 2026, received on November 20, 2026/,
      ),
    ).toBeInTheDocument();
    // What came needs no day any more.
    expect(screen.queryByRole('button', { name: 'Record that it came' })).not.toBeInTheDocument();
    const [who] = screen.getAllByLabelText('Whom it concerns');
    await userEvent.selectOptions(who as HTMLElement, ROSA);
    await userEvent.type(screen.getByLabelText('The day it was asked for'), '2026-11-10');
    await userEvent.type(screen.getByLabelText('The day it came'), '2026-11-12');
    await press('Record the request');
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toEqual({
      item: 'health',
      asked_on: '2026-11-10',
      received_on: '2026-11-12',
      person_id: ROSA,
    });
  });

  it('needs what it was and the day', async () => {
    const { posts } = open();
    await screen.findByLabelText('What was asked for');
    await press('Record the request');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose what was asked for');
    expect(posts()).toEqual([]);
  });

  it('comes', async () => {
    const { posts } = open({ requests: [WAITING] });
    const day = await screen.findByLabelText('The day this came: Proof of resources');
    await press('Record that it came');
    expect(posts()).toEqual([]); // not without a day
    await userEvent.type(day, '2026-11-20');
    await press('Record that it came');
    await screen.findByText(/^Nothing recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `/api${REQUESTS}/r1/received`,
      body: { received_on: '2026-11-20' },
    });
  });

  it('is retracted when recorded in error', async () => {
    const { posts } = open({ requests: [WAITING] });
    await screen.findByLabelText('What was asked for');
    await press('Recorded in error: Proof of resources');
    expect(posts()).toHaveLength(0);
    await press('Yes: Recorded in error: Proof of resources');
    await screen.findByText(/^Nothing recorded\./);
    expect(posts()[0]?.url).toBe(`/api${REQUESTS}/r1/retraction`);
  });

  it('says why it was refused', async () => {
    const refused = { detail: [{ type: 'received_before_asked' }] };
    open({ requests: [WAITING], post: () => respond(422, refused) });
    await screen.findByLabelText('What was asked for');
    await press('Recorded in error: Proof of resources');
    await press('Yes: Recorded in error: Proof of resources');
    expect(await screen.findByRole('alert')).toHaveTextContent('It cannot have come before');
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    open({ requests: [WAITING] });
    expect(
      await screen.findByText(/se pidió el 10 de noviembre de 2026 y todavía no se ha recibido/),
    ).toBeInTheDocument();
  });

  it.each([
    ['msp', [...WORKER, 'evidence:record']],
    ['ead', WORKER],
  ])('is not asked about on %s without need or permission', async (kind, permissions) => {
    const { reads } = open({ kind, permissions });
    await screen.findByText('Rosa Prueba (applicant)');
    expect(screen.queryByText('Information asked for')).not.toBeInTheDocument();
    expect(reads()).not.toContain(`/api${REQUESTS}`);
  });
});
