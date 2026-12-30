import { cleanup, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { todayInRhodeIsland } from '../lib/format';
import type { Delays } from '../lib/delays';
import type { HearingOfficerView } from '../lib/hearings';
import { fakeManager } from '../test/fakeAuth';
import { ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';

const HEARING_ID = '00000000-0000-4000-8000-000000000201';
const DETERMINATION_ID = '00000000-0000-4000-8000-000000000115';
const PATH = `/hearings/${HEARING_ID}`;
const OFFICER = ['profile:read', 'determination:read', 'determination:replay', 'hearing:decide'];

const VIEW: HearingOfficerView['view'] = {
  request: {
    id: HEARING_ID,
    program: 'msp',
    person_id: '00000000-0000-4000-8000-000000000001',
    application_id: '00000000-0000-4000-8000-000000000002',
    determination_id: DETERMINATION_ID,
    requested_on: '2026-11-20',
    channel: 'phone',
    reason: 'disagree with the income used',
    continued_benefits_elected: true,
    expedited: false,
    created_at: '2026-11-20T10:00:00Z',
    created_by: 'worker-0001',
  },
  schedule: null,
  decision: null,
  decide_by: '2027-02-18',
  on_hold: false,
  written: [],
  reopenings: [],
  day_notice: null,
  decision_notice: null,
  reinstate_until: null,
};

const DECISION = {
  id: 'd1',
  hearing_request_id: HEARING_ID,
  outcome: 'upheld' as const,
  decided_on: '2026-12-01',
  rationale: null,
  redecide_application_id: null,
  redecide_month: null,
  withdrawn_orally: null,
  created_at: '2026-12-01T10:00:00Z',
  created_by: 'officer-0001',
};

const OWED = { given_on: null, by: null, copies_owed: 0, in_time: null };

/** What the officer writes for a decision on the merits. */
const WORDS = {
  effect: 'Synthetic effect',
  facts: 'Synthetic facts',
  conclusions: 'Synthetic reasons',
  evidence: 'Synthetic evidence',
  regulations: 'Synthetic rules',
};

async function writeAll() {
  await userEvent.type(screen.getByLabelText('What it means for the household'), WORDS.effect);
  await userEvent.type(screen.getByLabelText('Findings of fact'), WORDS.facts);
  await userEvent.type(screen.getByLabelText('Reasons'), WORDS.conclusions);
  await userEvent.type(screen.getByLabelText('Evidence'), WORDS.evidence);
  await userEvent.type(screen.getByLabelText('Rules'), WORDS.regulations);
}

const choose = (outcome: string) =>
  userEvent.selectOptions(screen.getByLabelText('Outcome'), outcome);
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));
/** A decision can't be undone, so it is sent only once confirmed. */
const decide = async () => {
  await press('Record the decision');
  await press('Yes: Record the decision');
};

const DECISION = {
  id: 'd1',
  hearing_request_id: HEARING_ID,
  outcome: 'upheld' as const,
  decided_on: '2026-12-01',
  rationale: null,
  redecide_application_id: null,
  redecide_month: null,
  withdrawn_orally: null,
  created_at: '2026-12-01T10:00:00Z',
  created_by: 'officer-0001',
};

const OWED = { given_on: null, by: null, copies_owed: 0, in_time: null };

/** What the officer writes for a decision on the merits. */
const WORDS = {
  effect: 'Synthetic effect',
  facts: 'Synthetic facts',
  conclusions: 'Synthetic reasons',
  evidence: 'Synthetic evidence',
  regulations: 'Synthetic rules',
};

async function writeAll() {
  await userEvent.type(screen.getByLabelText('What it means for the household'), WORDS.effect);
  await userEvent.type(screen.getByLabelText('Findings of fact'), WORDS.facts);
  await userEvent.type(screen.getByLabelText('Reasons'), WORDS.conclusions);
  await userEvent.type(screen.getByLabelText('Evidence'), WORDS.evidence);
  await userEvent.type(screen.getByLabelText('Rules'), WORDS.regulations);
}

const choose = (outcome: string) =>
  userEvent.selectOptions(screen.getByLabelText('Outcome'), outcome);
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));

const NO_DELAYS: Delays = {
  deadline: 'medicaid_hearing',
  reasons: [{ reason: 'delay_requested', citation: '42 CFR 431.244(f)(4)(i)(A)' }],
  delays: [],
};

const REPLAY: HearingOfficerView['replay'] = {
  determination_id: DETERMINATION_ID,
  identical: true,
  outcome: 'pass',
  original_outcome: 'pass',
  code_changed: false,
  differences: [],
};

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const stub = (view = VIEW, replay = REPLAY, post = () => respond(201, { outcome: 'upheld' })) =>
  stubApi({
    permissions: OFFICER,
    get: {
      [`/v1${PATH}/officer-view`]: () => respond(200, { view, replay }),
      [`/v1${PATH}/delays`]: () => respond(200, NO_DELAYS),
    },
    post,
  });

describe('the hearing officer view', () => {
  it('shows the request and the replay result', async () => {
    stub();
    renderApp(PATH);
    expect(await screen.findByText('Medicare Savings Program')).toBeInTheDocument();
    expect(screen.getByText('November 20, 2026')).toBeInTheDocument();
    expect(screen.getByText('No day set yet')).toBeInTheDocument();
    expect(screen.getByText('February 18, 2027')).toBeInTheDocument();
    expect(screen.getByText('disagree with the income used')).toBeInTheDocument();
    expect(
      screen.getByText('Yes. Replaying the decision today gives exactly the same trace.'),
    ).toBeInTheDocument();
    // That page reads the application, which a hearing officer may not: no link to a refusal.
    expect(screen.queryByRole('link', { name: 'Back to the decision' })).toBeNull();
  });

  it('says when the replay differs', async () => {
    stub(VIEW, {
      ...REPLAY,
      identical: false,
      code_changed: true,
      differences: ['$.outcome'],
    });
    renderApp(PATH);
    expect(
      await screen.findByText('No. Replaying the decision today gives a different trace.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('The rules or the release have changed since this was decided.'),
    ).toBeInTheDocument();
    expect(screen.getByText('$.outcome')).toBeInTheDocument();
  });

  it('shows the decision once made, instead of the decide form', async () => {
    stub({ ...VIEW, decision: DECISION, decision_notice: OWED });
    renderApp(PATH);
    expect(await screen.findByText('Decided Upheld on December 1, 2026.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Record the decision' })).not.toBeInTheDocument();
  });

  it('decides the hearing in writing', async () => {
    const { posts } = stub();
    const { container } = renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await decide();
    expect(await screen.findByRole('alert')).toHaveTextContent('Fill in every part');
    expect(posts()).toEqual([]);
    await writeAll();
    expect(await axeViolations(container)).toEqual([]);
    await decide();
    expect(posts()[0]?.body).toMatchObject({
      outcome: 'upheld',
      written: { language: 'en', ...WORDS },
    });
  });

  it('reverses with a month to redecide', async () => {
    const { posts } = stub();
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await choose('Reversed');
    await userEvent.type(screen.getByLabelText('Month to redecide'), '2027-01');
    await writeAll();
    await decide();
    expect(posts()[0]?.body).toMatchObject({ outcome: 'reversed', redecide_month: '2027-01-01' });
  });

  it('dismisses it with the reasons only', async () => {
    const { posts } = stub();
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await choose('Dismissed');
    expect(screen.queryByLabelText('Findings of fact')).not.toBeInTheDocument();
    await decide();
    expect(await screen.findByRole('alert')).toHaveTextContent('A dismissal needs its reasons.');
    await userEvent.type(screen.getByLabelText('Reasons'), 'Synthetic reasons');
    await decide();
    expect(posts()[0]?.body).toMatchObject({
      outcome: 'dismissed',
      written: { language: 'en', conclusions: 'Synthetic reasons' },
    });
  });

  it('asks how a SNAP household withdrew, and nobody else', async () => {
    const { posts } = stub({ ...VIEW, request: { ...VIEW.request, program: 'snap' } });
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await choose('Withdrawn');
    await decide();
    expect(await screen.findByRole('alert')).toHaveTextContent('Say how the household withdrew.');
    await userEvent.click(screen.getByLabelText('By word of mouth'));
    await decide();
    expect(posts()[0]?.body).toMatchObject({ outcome: 'withdrawn', withdrawn_orally: true });
    expect(posts()[0]?.body).not.toHaveProperty('written');
  });

  it('warns when the household was not told of the day in time', async () => {
    const { posts } = stub(VIEW, REPLAY, () =>
      respond(422, { detail: [{ type: 'not_told_in_time' }] }),
    );
    renderApp(PATH);
    expect(await screen.findByText(/^The household was not given the notice/)).toHaveTextContent(
      'Decide only if the hearing was held all the same.',
    );
    await choose('Dismissed: the household did not appear');
    expect(screen.getByText(/^The household was not given the notice/)).toHaveTextContent(
      "its request can't be dismissed for not coming",
    );
    await decide();
    expect(posts()[0]?.body).toMatchObject({ outcome: 'no_show' });
    expect(await screen.findByRole('alert')).toHaveTextContent('Set another day.');
  });

  it('does not warn once it was', async () => {
    const day_notice = { given_on: '2026-11-25', by: '2026-12-01', copies_owed: 0, in_time: true };
    stub({ ...VIEW, day_notice });
    renderApp(PATH);
    expect(
      await screen.findByText('The household was told of the day on November 25, 2026.'),
    ).toBeInTheDocument();
    expect(screen.queryByText(/^The household was not given the notice/)).not.toBeInTheDocument();
  });

  it('adds the decision in another language', async () => {
    const { posts, container } = {
      ...stub({
        ...VIEW,
        decision: DECISION,
        decision_notice: OWED,
        written: [{ language: 'en', ...WORDS }],
      }),
      ...renderApp(PATH),
    };
    expect(await screen.findByText('Synthetic facts')).toBeInTheDocument();
    expect(screen.getByText(/^It is not written in every language yet/)).toBeInTheDocument();
    await userEvent.click(screen.getByText('Write it in another language, or correct it'));
    expect(screen.getByLabelText('Language it is written in')).toHaveValue('es');
    await press('Record the text');
    expect(await screen.findByRole('alert')).toHaveTextContent('Fill in every part');
    await writeAll();
    await press('Record the text');
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api/v1${PATH}/decision-text`,
        body: { language: 'es', ...WORDS },
      }),
    ]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when a text can no longer change', async () => {
    stub(
      {
        ...VIEW,
        decision: { ...DECISION, outcome: 'dismissed' },
        written: ['en', 'es'].map((language) => ({ language, conclusions: 'Synthetic' })),
      },
      REPLAY,
      () => respond(422, { detail: [{ type: 'already_given' }] }),
    );
    renderApp(PATH);
    await userEvent.click(await screen.findByText('Write it in another language, or correct it'));
    expect(screen.queryByText(/^It is not written in every/)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Reasons'), 'Synthetic reasons');
    await press('Record the text');
    expect(await screen.findByRole('alert')).toHaveTextContent('its text can');
  });

  it('cancels a dismissal for good cause', async () => {
    const { posts } = stub({ ...VIEW, decision: { ...DECISION, outcome: 'no_show' } });
    renderApp(PATH);
    await screen.findByRole('heading', { name: 'Good cause for not coming' });
    await press('Cancel the dismissal');
    expect(await screen.findByRole('alert')).toHaveTextContent('Give the day they asked.');
    await userEvent.type(screen.getByLabelText('The day they asked'), '2026-12-05');
    await press('Cancel the dismissal');
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api/v1${PATH}/vacate-dismissal`,
        body: { asked_on: '2026-12-05' },
      }),
    ]);
  });

  it('shows the officer the delays on record, and lets nobody but staff record one', async () => {
    stub();
    renderApp(PATH);
    expect(await screen.findByText('None recorded.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Why it is late')).not.toBeInTheDocument();
  });

  it('explains a 409 as already decided', async () => {
    stub(VIEW, REPLAY, () => respond(409, { detail: [{ type: 'already_decided' }] }));
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await writeAll();
    await decide();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This hearing has already been decided.',
    );
  });
});

describe('who may see it', () => {
  it('asks a signed-out visitor to sign in', async () => {
    stub();
    renderApp(PATH, fakeManager());
    expect(await screen.findByText(/^Sign in to see this hearing/)).toBeInTheDocument();
  });

  it.each([
    ['an assister', ASSISTER],
    ['staff who neither decide hearings nor record them', WORKER],
  ])('refuses %s', async (_, permissions) => {
    stubApi({ permissions });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your account cannot see hearings.');
  });

  it('shows who records hearings the request and its delays, never the replay or a decision to make', async () => {
    const { reads } = stubApi({
      permissions: [...WORKER, 'hearing:record'],
      get: {
        [`/v1${PATH}`]: () => respond(200, VIEW),
        [`/v1${PATH}/delays`]: () => respond(200, NO_DELAYS),
      },
    });
    renderApp(PATH);
    expect(await screen.findByLabelText('Why it is late')).toBeInTheDocument();
    expect(screen.getByText('disagree with the income used')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Record the decision' })).not.toBeInTheDocument();
    expect(reads()).not.toContain(`/api/v1${PATH}/officer-view`);
    expect(screen.getByRole('link', { name: 'Back to the decision' })).toHaveAttribute(
      'href',
      `/determinations/${DETERMINATION_ID}`,
    );
  });

  it('tells staff when there is no such hearing', async () => {
    stubApi({ permissions: [...WORKER, 'hearing:record'] });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no hearing with this number.',
    );
  });

  it('explains a 404', async () => {
    stubApi({
      permissions: OFFICER,
      get: { [`/v1${PATH}/officer-view`]: () => respond(404, {}) },
    });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no hearing with this number.',
    );
  });
});

describe('setting the day', () => {
  const STAFF = [...WORKER, 'hearing:record'];
  const SET: HearingOfficerView['view']['schedule'] = {
    id: 's1',
    hearing_request_id: HEARING_ID,
    scheduled_for: '2027-01-15T15:00:00Z',
    adjustment_conference: false,
    location: 'Room 2',
    less_notice: false,
    created_at: '2026-12-01T10:00:00Z',
    created_by: 'worker-0001',
  };

  function open(first = VIEW, then = first, post = () => respond(201, SET)) {
    let now = first;
    const stubbed = stubApi({
      permissions: STAFF,
      get: {
        [`/v1${PATH}`]: () => respond(200, now),
        [`/v1${PATH}/delays`]: () => respond(200, NO_DELAYS),
      },
      post: () => {
        now = then;
        return post();
      },
    });
    return { ...stubbed, ...renderApp(PATH) };
  }

  it('records the day, and then shows it', async () => {
    const { posts, container } = open(VIEW, { ...VIEW, schedule: SET });
    await screen.findByRole('heading', { name: 'Set the day' });
    await userEvent.click(screen.getByRole('button', { name: 'Record the day' }));
    expect(await screen.findByText('Give the day and the time.')).toBeInTheDocument();
    expect(posts()).toEqual([]);

    await userEvent.type(screen.getByLabelText('Day'), '2027-01-15');
    await userEvent.type(screen.getByLabelText('Time'), '10:00');
    await userEvent.type(screen.getByLabelText('Where, or how it is held'), 'Room 2');
    await userEvent.click(screen.getByRole('button', { name: 'Record the day' }));
    expect(
      await screen.findByText('January 15, 2027 at 10:00 AM (Room 2)', { exact: false }),
    ).toBeInTheDocument();
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api/v1${PATH}/schedule`,
        body: {
          scheduled_for: '2027-01-15T10:00',
          adjustment_conference: false,
          location: 'Room 2',
        },
      }),
    ]);
    expect(screen.getByRole('heading', { name: 'Change the day' })).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('can be an adjustment conference first, for SNAP only', async () => {
    const snap = { ...VIEW, request: { ...VIEW.request, program: 'snap' } };
    const { posts } = open(snap, {
      ...snap,
      schedule: { ...SET, adjustment_conference: true, location: null },
    });
    await userEvent.type(await screen.findByLabelText('Day'), '2027-01-15');
    await userEvent.type(screen.getByLabelText('Time'), '10:00');
    await userEvent.click(screen.getByLabelText(/^This is an adjustment conference/));
    await userEvent.click(screen.getByLabelText(/^The household asked for less notice/));
    await userEvent.click(screen.getByRole('button', { name: 'Record the day' }));
    expect(await screen.findByText(/^Adjustment conference: January 15, 2027/)).toBeInTheDocument();
    expect(posts()[0]?.body).toMatchObject({ adjustment_conference: true, less_notice: true });
  });

  it('says why it could not be recorded', async () => {
    open(VIEW, VIEW, () => respond(409, { detail: [{ type: 'already_decided' }] }));
    await userEvent.type(await screen.findByLabelText('Day'), '2027-01-15');
    await userEvent.type(screen.getByLabelText('Time'), '10:00');
    expect(screen.queryByLabelText(/adjustment conference/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Record the day' }));
    expect(await screen.findByText('This hearing has already been decided.')).toBeInTheDocument();
  });

  it.each([
    [true, 'Not known while a delay goes on'],
    [false, 'The time limit is not on record'],
  ])('says why there is no day to decide by (on hold: %s)', async (on_hold, words) => {
    open({ ...VIEW, decide_by: null, on_hold });
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it('reads the day to decide by again once a delay is recorded', async () => {
    const { posts } = open(VIEW, { ...VIEW, decide_by: null, on_hold: true }, () =>
      respond(201, NO_DELAYS),
    );
    await userEvent.selectOptions(
      await screen.findByLabelText('Why it is late'),
      'delay_requested',
    );
    await userEvent.type(screen.getByLabelText('The day the delay began'), '2026-12-01');
    await userEvent.click(screen.getByRole('button', { name: 'Record the delay' }));
    expect(await screen.findByText('Not known while a delay goes on')).toBeInTheDocument();
    expect(posts()).toHaveLength(1);
  });

  it('says by when the household is to be told, and when that was missed', async () => {
    const day_notice = { given_on: null, by: '2026-12-31', copies_owed: 0, in_time: null };
    open({ ...VIEW, schedule: SET, day_notice });
    expect(await screen.findByText(/^The household was not told of the day yet/)).toHaveTextContent(
      'To be given by December 31, 2026.',
    );
    expect(screen.getByRole('link', { name: 'Notice of the hearing' })).toHaveAttribute(
      'href',
      `${PATH}/notices/scheduled`,
    );
    cleanup();
    open({
      ...VIEW,
      schedule: SET,
      day_notice: { given_on: '2027-01-05', by: '2026-12-31', copies_owed: 1, in_time: false },
    });
    expect(
      await screen.findByText(/One representative still has to get a copy/),
    ).toBeInTheDocument();
    expect(screen.getByText(/^The notice was not given to everyone by December 31/)).toBeVisible();
  });

  it('records that a SNAP household took its withdrawal back', async () => {
    const snap = { ...VIEW, request: { ...VIEW.request, program: 'snap' } };
    const over = {
      ...snap,
      decision: { ...DECISION, outcome: 'withdrawn' as const, withdrawn_orally: true },
      decision_notice: { ...OWED, given_on: '2026-12-02', in_time: true },
      reinstate_until: '2026-12-17',
    };
    const again = {
      reason: 'reinstated' as const,
      asked_on: '2026-12-10',
      created_at: '2026-12-10T10:00:00Z',
      created_by: 'worker-0001',
    };
    const { posts, container } = open(over, { ...snap, reopenings: [again] });
    expect(await screen.findByText(/It can until December 17, 2026/)).toBeInTheDocument();
    expect(screen.getByText(/told how it ended on December 2, 2026/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.type(screen.getByLabelText('The day they asked'), '2026-12-10');
    await press('Record that the hearing goes on');
    expect(
      await screen.findByText(/withdrew its request, and took that back on December 10, 2026/),
    ).toBeInTheDocument();
    expect(posts()[0]?.url).toBe(`/api/v1${PATH}/reinstate`);
  });

  it('says why a withdrawal could not be taken back', async () => {
    const snap = { ...VIEW, request: { ...VIEW.request, program: 'snap' } };
    const decision = { ...DECISION, outcome: 'withdrawn' as const, withdrawn_orally: true };
    open({ ...snap, decision }, undefined, () =>
      respond(422, { detail: [{ type: 'asked_on_out_of_range' }] }),
    );
    await userEvent.type(await screen.findByLabelText('The day they asked'), '2026-01-01');
    await press('Record that the hearing goes on');
    expect(await screen.findByRole('alert')).toHaveTextContent('between the day the hearing ended');
  });
});

describe('its notices', () => {
  const NOTICE = {
    hearing_id: HEARING_ID,
    kind: 'decision',
    language: 'en',
    demo: false,
    dated: '2026-12-01',
    addressee: 'Ana Synthetic',
    title: 'The decision on your fair hearing',
    disclaimers: ['Synthetic disclaimer'],
    sections: [
      {
        id: 'facts',
        heading: 'The facts',
        passages: [{ text: 'Synthetic facts', items: [], lines: [], sources: [] }],
      },
    ],
    contacts: [{ label: 'Hearing office', name: 'Example', phone: '401-555-0102' }],
    copies: [{ representative: 'r1', name: 'Rowan Example', organization: null }],
  };
  const URL_ = `/v1${PATH}/notice?kind=decision&language=`;

  it('reads the notice and records it as given', async () => {
    const { posts, container } = {
      ...stubApi({
        permissions: [...WORKER, 'hearing:record', 'notice:record'],
        get: {
          [`${URL_}en`]: () => respond(200, NOTICE),
          [`${URL_}en&representative=r1`]: () => respond(200, NOTICE),
          [`/v1${PATH}/notice/given?kind=decision`]: () => respond(200, []),
        },
        post: () => respond(201, {}),
      }),
      ...renderApp(`${PATH}/notices/decision`),
    };
    expect(await screen.findByText('Synthetic facts')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the hearing' })).toHaveAttribute('href', PATH);
    expect(await axeViolations(container)).toEqual([]);
    await press('Record as given');
    await userEvent.selectOptions(screen.getByLabelText('Whose notice to show'), 'Rowan Example');
    await press('Record this copy as given');
    const given = {
      kind: 'decision',
      language: 'en',
      method: 'in_person',
      given_on: todayInRhodeIsland(),
    };
    expect(posts().map((p) => p.body)).toEqual([given, { ...given, representative: 'r1' }]);
  });

  it('says when the decision is not written in the language', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`${URL_}en`]: () => respond(409, { detail: [{ type: 'not_translated' }] }),
        [`/v1${PATH}/notice/given?kind=decision`]: () => respond(200, []),
      },
    });
    renderApp(`${PATH}/notices/decision`);
    expect(await screen.findByText(/is not written in this language yet/)).toBeInTheDocument();
  });

  it('has a page for the day of the hearing', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}/notice?kind=scheduled&language=en`]: () =>
          respond(409, { detail: [{ type: 'place_missing' }] }),
        [`/v1${PATH}/notice/given?kind=scheduled`]: () => respond(200, []),
      },
    });
    renderApp(`${PATH}/notices/scheduled`);
    expect(await screen.findByText(/it has to say where the hearing is/)).toBeInTheDocument();
  });
});
