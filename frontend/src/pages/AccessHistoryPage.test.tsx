/** Who used a person's record (#19, #48). Synthetic ids only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { AccessEvent, AccessHistory } from '../lib/accessHistory';
import { uuid } from '../test/decisions';
import { click, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const AUDITOR = ['profile:read', 'audit:read', 'determination:replay'];
const PERSON = uuid(4001);
const COPY = uuid(4002);
const PAGE = `/access-history/${PERSON}`;
const API = `/v1/audit/people/${PERSON}/access-history`;

const event = (n: number, change: Partial<AccessEvent>): AccessEvent => ({
  event_id: uuid(4100 + n),
  seq: 50 - n,
  occurred_at: '2026-12-21T15:00:00Z',
  actor_id: `actor-${n}`,
  actor_type: 'user',
  username: null,
  action: 'read',
  purpose: 'case_management',
  reason: null,
  resource_type: 'person_name',
  resource_ids: [uuid(4200)],
  data_classes: [],
  fields: [],
  outcome: 'success',
  ...change,
});

const HISTORY: AccessHistory = {
  person_id: PERSON,
  merged_person_ids: [COPY],
  events: [
    event(1, {
      username: 'worker1',
      action: 'reveal',
      purpose: 'break_the_glass',
      reason: 'Hearing tomorrow',
      resource_type: 'person_identifier',
      data_classes: ['pii'],
      fields: ['value:ssn'],
    }),
    event(2, { purpose: 'client_request' }),
    event(3, { actor_type: 'system', purpose: 'system_maintenance', action: 'disclose' }),
    event(4, { actor_type: 'service', outcome: 'denied' }),
  ],
  next_before: 46,
};

const rows = () =>
  within(screen.getByRole('table'))
    .getAllByRole('row')
    .slice(1)
    .map((row) =>
      within(row)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    );

describe("who used a person's record", () => {
  it('asks for the whole number, then shows who did what and why', async () => {
    stubApi({ permissions: AUDITOR, get: { [API]: () => respond(200, HISTORY) } });
    const { container } = renderApp('/access-history');
    const number = await screen.findByLabelText('Person number');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.type(number, '4001');
    await click('Show who used the record');
    expect(screen.getByText(/^This is not a person's number\./)).toBeVisible();
    expect(number).toHaveFocus();

    await userEvent.clear(number);
    await userEvent.type(number, PERSON);
    await click('Show who used the record');
    await screen.findByRole('table', { name: "Who used a person's record" });
    const when = 'December 21, 2026 at 10:00 AM';
    expect(rows()).toEqual([
      [
        when,
        'worker1',
        'Revealed an identifier in 1 record of person_identifierKinds of data: personally identifiable information.Fields: value:ssn',
        'Emergency access (reason required)Reason given: Hearing tomorrow',
        'Done',
      ],
      [
        when,
        'A sign-in with no staff user name on recordactor-2',
        'Read 1 record of person_name',
        'Request from the person',
        'Done',
      ],
      [
        when,
        "This system's own jobactor-3",
        'Sent outside the system 1 record of person_name',
        'System maintenance',
        'Done',
      ],
      [when, 'Another systemactor-4', 'Read 1 record of person_name', 'Case management', 'Refused'],
    ]);
    expect(screen.getByText(COPY)).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('goes to older events and back', async () => {
    const last = { ...HISTORY, merged_person_ids: [], events: [event(9, {})], next_before: null };
    const { asked } = stubApi({
      permissions: AUDITOR,
      get: {
        [API]: () => respond(200, HISTORY),
        [`${API}?before=46`]: () => respond(200, last),
      },
    });
    renderApp(PAGE);
    expect(await screen.findByRole('link', { name: 'Older' })).toBeVisible();
    expect(screen.queryByRole('link', { name: 'Newest' })).toBeNull();
    await userEvent.click(screen.getByRole('link', { name: 'Older' }));
    expect(await screen.findByText('actor-9')).toBeVisible();
    expect(screen.queryByText('Other records of the same person, included here')).toBeNull();
    expect(screen.queryByRole('link', { name: 'Older' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Newest' })).toHaveAttribute('href', PAGE);
    expect(screen.getByRole('link', { name: 'Look up another person' })).toHaveAttribute(
      'href',
      '/access-history',
    );
    expect(asked().filter((url) => url.includes('/audit/'))).toEqual([
      `/api${API}`,
      `/api${API}?before=46`,
    ]);
  });

  it.each([
    ['', 'The log has nothing about this number.'],
    ['?before=3', 'There is nothing older.'],
  ])('says when there is nothing (%s)', async (page, words) => {
    const none = { person_id: PERSON, merged_person_ids: [], events: [], next_before: null };
    stubApi({ permissions: AUDITOR, get: { [API + page]: () => respond(200, none) } });
    renderApp(PAGE + page);
    expect(await screen.findByText(new RegExp(`^${words.replace('?', '\\?')}`))).toBeVisible();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it.each([
    [403, "Your account can't see who used a person's record."],
    [422, "This is not a person's number."],
    [500, 'The history could not be loaded.'],
  ])('explains a %i', async (status, words) => {
    stubApi({ permissions: AUDITOR, get: { [API]: () => respond(status, {}) } });
    renderApp(PAGE);
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
  });

  it('is for auditors and supervisors, and only they see the link to it', async () => {
    const { reads } = stubApi({ permissions: WORKER });
    renderApp(PAGE);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Only auditors and supervisors can.',
    );
    expect(screen.queryByRole('link', { name: 'Access history' })).toBeNull();
    expect(reads()).toEqual([]);
    cleanup();

    stubApi({ permissions: AUDITOR });
    renderApp('/access-history');
    expect(await screen.findByRole('link', { name: 'Access history' })).toHaveAttribute(
      'href',
      '/access-history',
    );
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: AUDITOR, get: { [API]: () => respond(200, HISTORY) } });
    renderApp(PAGE);
    await screen.findByRole('table', { name: 'Quién usó el expediente de una persona' });
    expect(rows()[2]?.[1]).toBe('Un proceso de este sistemaactor-3');
  });
});
