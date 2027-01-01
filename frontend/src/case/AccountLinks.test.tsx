/** Online access on a person's case (#20). Synthetic people only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { AccountLink } from '../lib/accountLinks';
import type { StaffCase } from '../lib/people';
import type { Representative } from '../lib/representatives';
import { uuid } from '../test/decisions';
import { noTmsisRecords, renderApp, respond, stubApi, WORKER } from '../test/intake';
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
const REP: Representative = {
  program: 'medicaid',
  name: 'Rowan Example',
  basis: 'designation',
  signed_on: '2026-11-02',
  notices: true,
  lineage_id: uuid(801),
  valid_from: '2026-11-02',
  valid_to: null,
};
const ENDED_REP: Representative = {
  ...REP,
  name: 'Sky Example',
  lineage_id: uuid(802),
  valid_to: '2026-11-10',
};
const link = (more: Partial<AccountLink>): AccountLink => ({
  link_id: uuid(811),
  person_id: ROSA,
  kind: 'self',
  representative: null,
  issued_at: '2026-12-01T15:00:00Z',
  expires_at: '2026-12-15T15:00:00Z',
  linked: false,
  linked_at: null,
  ended_at: null,
  ...more,
});
const LINKS = `/v1/people/${ROSA}/account-links`;

function show(
  links: AccountLink[][],
  post: (url: string) => Promise<unknown> = () => respond(500, {}),
  permissions = [...WORKER, 'account:link'],
) {
  const answers = [...links];
  const tools = stubApi({
    permissions,
    post,
    get: {
      ...noTmsisRecords(ROSA),
      [`/v1/people/${ROSA}`]: () => respond(200, CASE),
      [`/v1/people/${ROSA}/history`]: () => respond(200, { records: [] }),
      [`/v1/people/${ROSA}/representatives`]: () =>
        respond(200, { representatives: [REP, ENDED_REP] }),
      [LINKS]: () => respond(200, { links: answers.length > 1 ? answers.shift() : answers[0] }),
    },
  });
  return { ...tools, ...renderApp(`/people/${ROSA}`) };
}

const access = () =>
  within(
    screen
      .getByRole('heading', { level: 2, name: 'Online access' })
      .closest('section') as HTMLElement,
  );

describe('online access', () => {
  it('lists who was given a code, and how it stands', async () => {
    const { container } = show([
      [
        link({ link_id: uuid(812), linked: true, linked_at: '2026-12-02T15:00:00Z' }),
        link({
          link_id: uuid(813),
          kind: 'representative',
          representative: REP.lineage_id,
          ended_at: '2026-12-03T15:00:00Z',
        }),
        link({ link_id: uuid(814), kind: 'representative', representative: uuid(899) }),
      ],
    ]);
    const items = await within(
      (await screen.findByRole('heading', { level: 2, name: 'Online access' })).closest(
        'section',
      ) as HTMLElement,
    ).findAllByRole('listitem');
    expect(items.map((i) => i.textContent)).toEqual([
      'For them: in use since December 2, 2026 at 10:00 AM End this access',
      'For their representative, Rowan Example: ended December 3, 2026 at 10:00 AM',
      'For their representative, a representative: not used yet; the code works until December 15, 2026 at 10:00 AM End this access',
    ]);
    // A code for the representative whose designation holds, not the one that ended.
    expect(access().getByRole('button', { name: 'Give Rowan Example a code' })).toBeInTheDocument();
    expect(access().queryByRole('button', { name: 'Give Sky Example a code' })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('gives a code once, and ends access', async () => {
    const issued = { ...link({}), code: 'ABCD-EFGH-JKMN' };
    const { posts } = show([[], [link({})], [link({ ended_at: '2026-12-03T15:00:00Z' })]], (url) =>
      url.endsWith('/end')
        ? respond(200, link({ ended_at: '2026-12-03T15:00:00Z' }))
        : respond(201, issued),
    );
    expect(await screen.findByText('Nobody has been given a code yet.')).toBeInTheDocument();
    await userEvent.click(access().getByRole('button', { name: 'Give them a code' }));
    expect(await screen.findByText('ABCD-EFGH-JKMN')).toBeInTheDocument();
    expect(access().getByRole('status')).toHaveTextContent(
      /Give it only to the person it is for\. It will not be shown again\.ABCD-EFGH-JKMNIt works once, until December 15, 2026/,
    );
    expect(posts()[0]).toMatchObject({
      url: `/api${LINKS}`,
      body: { kind: 'self', representative: null },
    });
    await userEvent.click(access().getByRole('button', { name: 'I gave it to them' }));
    expect(screen.queryByText('ABCD-EFGH-JKMN')).toBeNull();

    await userEvent.click(await access().findByRole('button', { name: 'End this access' }));
    await userEvent.click(access().getByRole('button', { name: 'Yes: End this access' }));
    expect(await access().findByText(/ended December 3, 2026/)).toBeInTheDocument();
    expect(posts()[1]?.url).toBe(`/api${LINKS}/${uuid(811)}/end`);
  });

  it('gives a representative their code, and says when nothing could be done', async () => {
    const { posts } = show([[]], () => respond(500, {}));
    await screen.findByRole('heading', { level: 2, name: 'Online access' });
    await userEvent.click(
      await access().findByRole('button', { name: 'Give Rowan Example a code' }),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Something went wrong and nothing changed. Try again.',
    );
    expect(posts()[0]?.body).toEqual({ kind: 'representative', representative: REP.lineage_id });
  });

  it('says when access could not be loaded', async () => {
    stubApi({
      permissions: [...WORKER, 'account:link'],
      get: {
        ...noTmsisRecords(ROSA),
        [`/v1/people/${ROSA}`]: () => respond(200, CASE),
        [`/v1/people/${ROSA}/history`]: () => respond(200, { records: [] }),
        [`/v1/people/${ROSA}/representatives`]: () => respond(500, {}),
        [LINKS]: () => respond(500, {}),
      },
    });
    renderApp(`/people/${ROSA}`);
    expect(
      await screen.findByText('Online access could not be loaded. Try again later.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Give them a code' })).toBeInTheDocument();
  });

  it('is only for those who may give codes', async () => {
    show([[]], undefined, WORKER);
    await screen.findByText('Rosa Prueba');
    expect(screen.queryByRole('heading', { name: 'Online access' })).toBeNull();
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    show([[link({})]]);
    expect(
      await screen.findByText(/^Para la persona: todavía sin usar; el código sirve hasta el/),
    ).toBeInTheDocument();
  });
});
