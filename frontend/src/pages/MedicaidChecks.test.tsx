/** The checks, proof and community engagement a worker records on a Medicaid application (#43,
 * #46), on the page that decides it. */
import { act, cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { engagementMonths } from '../lib/medicaidChecks';
import { PROGRAMS, type MedicaidKind } from '../lib/ssiApplications';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import { LTSS_OPEN, MAGI_APPLICATION, MSP_APPLICATION, NICO, ROSA, TOMAS } from '../test/ssi';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const refusal = (type: string) => respond(409, { detail: [{ type, loc: ['path'], msg: 'x' }] });

async function open(
  kind: MedicaidKind,
  post: (url: string) => Promise<unknown> = () => respond(204, null),
  permissions = [...WORKER, 'evidence:record'],
) {
  const application = {
    ...(kind === 'magi' ? MAGI_APPLICATION : MSP_APPLICATION),
    application_id: MSP_APPLICATION.application_id,
  };
  const id = application.application_id;
  const api = `${PROGRAMS[kind].api}/${id}`;
  const calls = stubApi({
    permissions,
    post,
    get: {
      [api]: () => respond(200, application),
      [`${api}/determinations`]: () => respond(200, []),
      [`${api}/answers`]: () =>
        respond(200, kind === 'ltss' ? LTSS_OPEN : { people: [], figures_open: false }),
      [`/v1/medicaid/applications/${id}/delays`]: () => respond(200, { reasons: [], delays: [] }),
      [`/v1/medicaid/applications/${id}/requests`]: () => respond(200, { requests: [] }),
    },
  });
  const view = renderApp(`${PROGRAMS[kind].path}/${id}`);
  await screen.findByRole('button', { name: 'Decide now' });
  await waitFor(() => expect(screen.queryByText(/^Loading/)).toBeNull());
  return { ...calls, ...view, api: `/api${api}` };
}

const form = (title: string) =>
  within(screen.getByRole('heading', { level: 3, name: title }).closest('form') as HTMLElement);
const proof = () => form('Record proof');
const why = () => form('Record why income differs');
const month = () => form('What someone did in a month');
const exclusions = () => form('Why it may not apply to someone');
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));

const SSI_CHECKS = [
  'Ask about income (wage data and Social Security)',
  'Ask about bank accounts',
  'Ask about citizenship and immigration status',
] as const;

describe('recording a status after filing', () => {
  const status = () => form('Record someone’s citizenship or immigration status');
  const choose = (label: RegExp | string, value: string) =>
    userEvent.selectOptions(status().getByLabelText(label), value);

  it('asks only about those applying, and sends what they said', async () => {
    const { posts, api, container } = await open('msp');
    const whose = status().getByLabelText('Who is it about?');
    const offered = within(whose)
      .getAllByRole('option')
      .map((o) => o.getAttribute('value'));
    const applying = MSP_APPLICATION.people.filter((p) => p.applying).map((p) => p.person_id);
    expect(offered.filter(Boolean).sort()).toEqual([...applying].sort());
    await userEvent.selectOptions(whose, applying[0] as string);
    await choose('Citizenship or immigration status', 'lawful_permanent_resident');
    await userEvent.type(status().getByLabelText(/^When did they get/), '2015-05-20');
    await choose(/^What status did they have before/, 'refugee');
    await userEvent.click(status().getByRole('radio', { name: 'No' }));
    await choose('How you know', 'self_attested');
    expect(await axeViolations(container)).toEqual([]);
    await press('Record the status');
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `${api}/status-answer`,
      body: {
        person_id: applying[0],
        citizenship_status: 'lawful_permanent_resident',
        status_since: '2015-05-20',
        prior_status: 'refugee',
        military_connection: false,
        source: 'self_attested',
      },
    });
  });

  it('sends nothing while an answer is missing', async () => {
    const { posts } = await open('ead');
    await press('Record the status');
    expect(await screen.findByText(/Check the answers marked above/)).toBeInTheDocument();
    expect(posts()).toEqual([]);
  });

  it('says so when the status is already proved', async () => {
    await open('ltss', () => refusal('already_proved'));
    await userEvent.selectOptions(status().getByLabelText('Who is it about?'), ROSA);
    await choose('Citizenship or immigration status', 'us_citizen');
    await choose('How you know', 'caseworker');
    await press('Record the status');
    expect(await screen.findByRole('alert')).toHaveTextContent('already proved');
  });
});

describe('asking electronic sources', () => {
  it.each([
    ['msp', [...SSI_CHECKS]],
    ['ead', [...SSI_CHECKS]],
    ['ltss', [...SSI_CHECKS]],
    ['magi', ['Ask about income (wage data)', 'Ask about citizenship and immigration status']],
  ] as const)('offers what %s checks', async (kind, names) => {
    await open(kind);
    const buttons = screen.getAllByRole('button', { name: /^Ask about/ });
    expect(buttons.map((b) => b.textContent)).toEqual(names);
  });

  it('asks for a month, and says how many were asked and never what was found', async () => {
    const { posts, api, container } = await open('msp', () =>
      respond(200, { asked: 1, without_ssn: 1 }),
    );
    await userEvent.selectOptions(screen.getByLabelText('Ask for'), '2027-11-01');
    await press('Ask about bank accounts');
    const said = await screen.findByText(/^Bank accounts:/);
    expect(said).toHaveTextContent(
      'Bank accounts: 1 person was asked about. 1 person could not be asked about, because no Social Security number is on record. Decide again to use it.',
    );
    expect(posts()).toEqual([
      expect.objectContaining({ url: `${api}/asset-check`, body: { month: '2027-11-01' } }),
    ]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('without a month, asks for the month of application', async () => {
    const { posts } = await open('magi', () =>
      respond(200, { asked: 3, confirmed: 2, without_ssn: 0 }),
    );
    await press('Ask about citizenship and immigration status');
    expect(
      await screen.findByText(/3 people were asked about\. 2 were confirmed\. Decide/),
    ).toBeInTheDocument();
    expect(posts()[0]?.body).toEqual({});
  });

  it('says how many had a record of income, when the API does', async () => {
    await open('magi', () => respond(200, { asked: 3, found: 1, without_ssn: 0 }));
    await press('Ask about income (wage data)');
    expect(
      await screen.findByText(/^Income: 3 people were asked about\. 1 had a record\./),
    ).toBeInTheDocument();
  });

  it('says so when the source refuses, and nothing else', async () => {
    await open('ead', () => refusal('refused'));
    await press('Ask about bank accounts');
    expect(await screen.findByRole('alert')).toHaveTextContent('Nothing was asked or recorded.');
    expect(screen.queryByText(/^Bank accounts:/)).toBeNull();
  });
});

describe('recording proof and explanations', () => {
  it('offers whose income may count, applying or not', async () => {
    const { posts, api } = await open('msp');
    await userEvent.selectOptions(
      proof().getByLabelText('What the documents prove'),
      'Resources, such as a bank statement or a deed',
    );
    await userEvent.selectOptions(proof().getByLabelText('Whose'), 'Tomás Prueba');
    await press('Record the proof');
    expect(await screen.findByText('Recorded. Decide again to use it.')).toBeInTheDocument();
    expect(posts()).toEqual([
      expect.objectContaining({ url: `${api}/resource-proof`, body: { person_id: TOMAS } }),
    ]);
    expect(proof().getByLabelText('Whose')).toHaveValue('');
  });

  it('has no resources to prove for MAGI, and nothing on why income differs for the others', async () => {
    await open('magi');
    expect(proof().queryByRole('option', { name: /^Resources/ })).toBeNull();
    expect(proof().getByRole('option', { name: /^Citizenship/ })).toBeInTheDocument();
    cleanup();
    await open('ead');
    expect(screen.queryByText('Record why income differs')).toBeNull();
    expect(screen.queryByText('Work and community engagement')).toBeNull();
  });

  it('asks for both answers before it sends anything', async () => {
    const { posts } = await open('magi');
    await press('Record the proof');
    await press('Record the explanation');
    expect(screen.getAllByRole('alert')).toHaveLength(2);
    expect(posts()).toEqual([]);
  });

  it.each([
    ['nothing_to_prove', () => refusal('nothing_to_prove'), /nothing of this kind waiting/],
    ['404', () => respond(404, { detail: 'not found' }), /no longer on record/],
    ['500', () => respond(500, {}), /could not be recorded/],
  ])('says why nothing was recorded: %s', async (_, post, said) => {
    await open('magi', post);
    await userEvent.selectOptions(proof().getByLabelText('What the documents prove'), 'income');
    await userEvent.selectOptions(proof().getByLabelText('Whose'), ROSA);
    await press('Record the proof');
    expect(await screen.findByRole('alert')).toHaveTextContent(said);
    expect(proof().getByLabelText('Whose')).toHaveValue(ROSA); // kept, to try again
  });

  it('records an explanation Rhode Island accepts', async () => {
    const { posts, api } = await open('magi');
    const reasons = why().getByLabelText('The explanation given');
    expect(within(reasons).getAllByRole('option')).toHaveLength(19); // 18, and none chosen
    await userEvent.selectOptions(reasons, 'Works fewer hours');
    await userEvent.selectOptions(why().getByLabelText('Who gave it'), TOMAS);
    await press('Record the explanation');
    await screen.findByText('Recorded. Decide again to use it.');
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `${api}/income-explanation`,
        body: { person_id: TOMAS, explanation: 'decrease_in_hours' },
      }),
    ]);
  });
});

describe('recording community engagement', () => {
  const whom = async (area: ReturnType<typeof month>, source = 'They said so') => {
    await userEvent.selectOptions(area.getByLabelText('Whom it is about'), 'Rosa Prueba');
    await userEvent.selectOptions(area.getByLabelText('How you know'), source);
  };

  it('records a month as a whole, and keeps whom it is about for the next', async () => {
    const { posts, api, container } = await open('magi');
    const m = month();
    await whom(m, 'A document shows it');
    // Tomás doesn't apply, so he has nothing to show.
    expect(m.queryByRole('option', { name: 'Tomás Prueba' })).toBeNull();
    await userEvent.selectOptions(m.getByLabelText('Month'), '2026-11-01');
    await userEvent.type(m.getByLabelText('Hours of work in the month'), '42.5');
    expect(m.queryByLabelText('Credit hours')).toBeNull();
    await userEvent.selectOptions(m.getByLabelText('School'), 'less_than_half_time');
    await userEvent.type(m.getByLabelText('Credit hours'), '3');
    await userEvent.click(m.getByLabelText('Travel for serious medical care'));
    expect(m.queryByLabelText(/High unemployment/)).toBeNull(); // not offered in Rhode Island
    expect(await axeViolations(container)).toEqual([]);
    await press('Record this month');
    await screen.findByText('Recorded. Decide again to use it.');
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `${api}/community-engagement`,
        body: {
          person_id: ROSA,
          source: 'document',
          months: [
            {
              month: '2026-11-01',
              work_hours: '42.5',
              education: 'less_than_half_time',
              credit_hours: '3',
              hardship: ['medical_travel'],
            },
          ],
        },
      }),
    ]);
    expect(m.getByLabelText('Whom it is about')).toHaveValue(ROSA);
    expect(m.getByLabelText('Month')).toHaveValue('');
    expect(m.getByLabelText('Hours of work in the month')).toHaveValue('');
  });

  it('leaves out class hours typed before the answer about school changed', async () => {
    const { posts } = await open('magi');
    const m = month();
    await whom(m);
    await userEvent.selectOptions(m.getByLabelText('Month'), '2026-11-01');
    await userEvent.selectOptions(m.getByLabelText('School'), 'less_than_half_time');
    await userEvent.type(m.getByLabelText('Hours in class in the month'), '20');
    await userEvent.selectOptions(m.getByLabelText('School'), 'half_time');
    await press('Record this month');
    await screen.findByText('Recorded. Decide again to use it.');
    expect(posts()[0]?.body.months).toEqual([{ month: '2026-11-01', education: 'half_time' }]);
  });

  it('sends nothing until it says whom, which month and something about it, in hours', async () => {
    const { posts } = await open('magi');
    const m = month();
    const refused = async (said: string) => {
      await press('Record this month');
      expect(m.getByRole('alert')).toHaveTextContent(said);
    };
    await refused('Say whom it is about, how you know, and which month.');
    await whom(m);
    await userEvent.selectOptions(m.getByLabelText('Month'), '2026-11-01');
    await refused('Give at least one answer.');
    const hours = m.getByLabelText('Hours of work in the month');
    for (const wrong of ['745', 'many', '-4', '1.234']) {
      await userEvent.clear(hours);
      await userEvent.type(hours, wrong);
      await refused('Give hours as a number');
    }
    expect(posts()).toEqual([]);
  });

  it('records only the exclusions answered', async () => {
    const { posts } = await open('magi');
    const x = exclusions();
    await press('Record these answers');
    expect(x.getByRole('alert')).toHaveTextContent('Say whom it is about and how you know.');
    await userEvent.selectOptions(x.getByLabelText('Whom it is about'), 'Nico Prueba');
    await userEvent.selectOptions(x.getByLabelText('How you know'), 'caseworker');
    await press('Record these answers');
    expect(x.getByRole('alert')).toHaveTextContent('Give at least one answer.');
    await userEvent.selectOptions(x.getByLabelText('Do they work seasonally?'), 'No');
    await userEvent.selectOptions(x.getByLabelText('Did they recently have a baby?'), 'Yes');
    await press('Record these answers');
    await screen.findByText('Recorded. Decide again to use it.');
    expect(posts().map((p) => p.body)).toEqual([
      {
        person_id: NICO,
        source: 'caseworker',
        exclusions: { postpartum: true, seasonal_worker: false },
      },
    ]);
  });

  it('can be about any month from a year before the application to this one', () => {
    const months = engagementMonths('2027-01-06', '2027-03-20');
    expect(months[0]).toBe('2027-03-01');
    expect(months.at(-1)).toBe('2026-01-01');
    expect(months).toHaveLength(15);
  });
});

describe('who sees them', () => {
  it('is nobody without the permission to record evidence', async () => {
    await open('magi', undefined, WORKER);
    expect(screen.queryByText('Checks and proof')).toBeNull();
    expect(screen.queryByText('Work and community engagement')).toBeNull();
  });

  it('is in Spanish', async () => {
    await open('magi', () => respond(200, { asked: 1, found: 0, without_ssn: 0 }));
    await act(() => i18n.changeLanguage('es'));
    await userEvent.click(
      await screen.findByRole('button', { name: 'Consultar ingresos (datos de salarios)' }),
    );
    expect(await screen.findByText(/^Ingresos: se consultó sobre 1 persona\./)).toBeInTheDocument();
    expect(screen.getByText('Trabajo y participación comunitaria')).toBeInTheDocument();
  });
});
