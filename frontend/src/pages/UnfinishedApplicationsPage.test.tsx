import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { emptyDraft } from '../intake/draft';
import { FORMAT } from '../intake/saved';
import type { DraftSummary, OpenedDraft } from '../lib/applicationDrafts';
import { fakeManager } from '../test/fakeAuth';
import { click, fillPerson, renderApp, respond, stubApi, twoPeople } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const WORKER = ['profile:read', 'person:read', 'person:write'];
const LIST = '/v1/application-drafts';
const key = (n: number) => `00000000-0000-4000-8000-00000000043${n}`;
const step = (name: string | RegExp) => screen.findByRole('heading', { level: 2, name });
const saved =
  (version: number, at = '2026-12-02T15:00:00Z') =>
  (url: string) =>
    respond(version === 1 ? 201 : 200, {
      submission_key: url.split('/').pop(),
      version,
      saved_at: at,
    });

const ANA: DraftSummary = {
  submission_key: key(1),
  form: 'one',
  version: 3,
  application_date: '2026-11-20',
  names: [
    { given_name: 'Ana', family_name: 'Prueba' },
    { given_name: 'Luis', family_name: 'Prueba' },
  ],
  created_at: '2026-11-20T14:00:00Z',
  saved_at: '2026-12-01T15:30:00Z',
  saved_by_you: false,
};
const BLANK: DraftSummary = {
  ...ANA,
  submission_key: key(2),
  form: 'snap',
  version: 1,
  application_date: null,
  names: [{ given_name: '', family_name: '' }],
  saved_by_you: true,
};
const anaOpened = (content?: Record<string, unknown>): OpenedDraft => ({
  ...ANA,
  content: content ?? {
    format: FORMAT,
    draft: { ...emptyDraft('one'), people: twoPeople().people, nextPerson: 3 },
    step: 'people',
    reviewed: false,
  },
});

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

/** The list as it is on each read, the last one repeating. */
function lists(...found: DraftSummary[][]) {
  let n = 0;
  return () => respond(200, { drafts: found[Math.min(n++, found.length - 1)] });
}

/** The form's line about the latest save. */
const saveLine = () =>
  screen
    .getAllByRole('status')
    .find((s) => /Saved|Saving/.test(s.textContent ?? '')) as HTMLElement;
const toTheList = () =>
  userEvent.click(
    within(screen.getByRole('navigation')).getByRole('link', { name: 'Unfinished applications' }),
  );

const row = (name: string | RegExp) =>
  within(screen.getByRole('rowheader', { name }).closest('tr') as HTMLElement);

describe('saving an application to finish later', () => {
  it('saves what was typed, and says so', async () => {
    const versions = [saved(1), saved(2, '2026-12-02T15:05:00Z')];
    const { puts } = stubApi({
      permissions: WORKER,
      put: (url) => (versions.shift() ?? saved(9))(url),
    });
    renderApp('/apply');
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Ana', born: '1950-01-02' });
    await click('Save to finish later');

    expect(await screen.findByText(/^Saved December 2, 2026 at 10:00/)).toBeInTheDocument();
    expect(saveLine()).toHaveTextContent(
      'Anyone who enters applications can finish it. Unfinished applications',
    );
    expect(within(saveLine()).getByRole('link')).toHaveAttribute('href', '/apply/unfinished');
    const [first] = puts();
    const draft = (first?.body.content as { draft: { submission_key: string } }).draft;
    expect(first?.url).toBe(`/api${LIST}/${draft.submission_key}`);
    expect(first?.body).toMatchObject({
      form: 'one',
      version: 0,
      names: [{ given_name: 'Ana', family_name: 'Prueba' }],
      content: { format: FORMAT, step: 'people', reviewed: false },
    });

    await userEvent.type(screen.getByLabelText('First name'), 'x');
    expect(saveLine()).toHaveTextContent(/and changed since/);
    await click('Save to finish later');
    expect(await screen.findByText(/^Saved December 2, 2026 at 10:05/)).toBeInTheDocument();
    expect(puts()[1]?.body).toMatchObject({ version: 1, names: [{ given_name: 'Anax' }] });
  });

  it('asks what to do when someone else saved it since', async () => {
    const get: Record<string, () => Promise<unknown>> = {};
    const replies = [() => respond(409, { detail: [{ type: 'stale', loc: [], msg: '' }] })];
    const { puts } = stubApi({
      permissions: WORKER,
      get,
      put: (url) => (replies.shift() ?? saved(6))(url),
    });
    const { container } = renderApp('/snap/apply');
    await step(/^Step 1 of \d+: People$/);
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Save to finish later');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/^Someone else saved this application after you opened it/);
    expect(await axeViolations(container)).toEqual([]);
    const path = (puts()[0]?.url ?? '').replace('/api', '');
    get[path] = () => respond(200, { ...anaOpened(), form: 'snap', version: 5 });
    await userEvent.click(within(alert).getByRole('button', { name: 'Save mine in its place' }));
    expect(await screen.findByText(/^Saved December 2, 2026/)).toBeInTheDocument();
    expect(puts()[1]?.body).toMatchObject({ version: 5, names: [{ given_name: 'Ana' }] });
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('opens the saved one instead, or says it is gone', async () => {
    const get: Record<string, () => Promise<unknown>> = {};
    const replies = [
      () => respond(409, { detail: [] }),
      () => respond(410, { detail: 'draft filed' }),
      () => Promise.reject(new TypeError('offline')),
      () => respond(401, {}),
      () => respond(403, {}),
    ];
    const { puts } = stubApi({
      permissions: WORKER,
      get,
      put: () => (replies.shift() ?? (() => respond(500, {})))(),
    });
    renderApp('/snap/apply');
    await step(/^Step 1 of \d+: People$/);
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Save to finish later');
    const path = (puts()[0]?.url ?? '').replace('/api', '');
    const theirs = twoPeople();
    get[path] = () =>
      respond(200, {
        ...anaOpened({ format: FORMAT, draft: theirs, step: 'people', reviewed: false }),
        form: 'snap',
        submission_key: path.split('/').pop(),
      });
    await click('Open the saved one instead');
    await screen.findByDisplayValue('Luis');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(saveLine()).toHaveTextContent(/^Saved December 1, 2026/);

    for (const said of [
      /^This application was filed or thrown away since/,
      /^It may not have been saved: there was no answer/,
      /^You were signed out, so it was not saved/,
      /^Your account cannot save applications/,
    ]) {
      await click('Save to finish later');
      expect(await screen.findByRole('alert')).toHaveTextContent(said);
    }
    // What was typed is still there.
    expect(screen.getByDisplayValue('Luis')).toBeInTheDocument();
  });
});

describe('the unfinished applications', () => {
  it('lists them, and finishes one in its own form', async () => {
    const { puts, reads } = stubApi({
      permissions: WORKER,
      get: { [LIST]: lists([ANA, BLANK]), [`${LIST}/${key(1)}`]: () => respond(200, anaOpened()) },
      put: saved(4),
    });
    const { container } = renderApp('/apply/unfinished');
    await screen.findByRole('table');
    const [, ana, blank] = screen.getAllByRole('row');
    expect(ana).toHaveTextContent(
      /^Ana Prueba, Luis PruebaSeveral programsNovember 20, 2026December 1, 2026 at 10:30 AM, by someone else/,
    );
    expect(blank).toHaveTextContent(/^No name yetSNAPNot entered yet.*, by you/);
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
    expect(await step('Step 1 of 8: People')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Luis')).toBeInTheDocument();
    expect(reads()).toEqual([`/api${LIST}`, `/api${LIST}/${key(1)}`]);

    // Saved again over the version it was opened at, with its own key.
    await click('Save to finish later');
    await screen.findByText(/^Saved December 2, 2026/);
    expect(puts()[0]?.url).toBe(`/api${LIST}/${key(1)}`);
    expect(puts()[0]?.body).toMatchObject({ version: 3 });
  });

  it('throws one away once asked, and goes back to one already open', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      get: {
        [LIST]: lists([ANA, BLANK], [ANA], [ANA]),
        [`${LIST}/${key(1)}`]: () => respond(200, anaOpened()),
      },
      post: () => respond(204, null),
    });
    renderApp('/apply/unfinished');
    await screen.findByRole('table');
    await userEvent.click(row('No name yet').getByRole('button', { name: 'Throw it away' }));
    expect(row('No name yet').getByRole('group')).toHaveTextContent(
      'Throw this application away? What was typed is erased, and nothing is filed.',
    );
    await userEvent.click(row('No name yet').getByRole('button', { name: 'Keep it' }));
    expect(posts()).toEqual([]);
    await userEvent.click(row('No name yet').getByRole('button', { name: 'Throw it away' }));
    await userEvent.click(
      within(row('No name yet').getByRole('group')).getByRole('button', { name: 'Throw it away' }),
    );
    expect(await screen.findByText('The application was thrown away.')).toBeInTheDocument();
    expect(posts().map((p) => p.url)).toEqual([`/api${LIST}/${key(2)}/discard`]);
    await vi.waitFor(() => expect(screen.queryByText('No name yet')).toBeNull());

    // Open it, come back, and open it again: the form already holds it.
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
    await step('Step 1 of 8: People');
    await userEvent.type(screen.getAllByLabelText('First name')[0] as HTMLElement, 'y');
    await toTheList();
    await screen.findByRole('rowheader', { name: /^Ana/ });
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
    await step('Step 1 of 8: People');
    expect(screen.getByDisplayValue('Anay')).toBeInTheDocument();
  });

  it('asks before putting a saved one over answers not saved', async () => {
    stubApi({
      permissions: WORKER,
      get: { [LIST]: lists([ANA]), [`${LIST}/${key(1)}`]: () => respond(200, anaOpened()) },
    });
    renderApp('/apply');
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Rosa', born: '1960-01-02' });
    await toTheList();
    await screen.findByRole('table');
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
    expect(row(/^Ana/).getByRole('group')).toHaveTextContent(
      'The Several programs form has answers that are not saved. Opening this application puts it in their place.',
    );
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Keep my answers' }));
    expect(row(/^Ana/).queryByRole('group')).toBeNull();
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Open it anyway' }));
    await step('Step 1 of 8: People');
    expect(screen.getByDisplayValue('Luis')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Rosa')).toBeNull();
  });

  it('says when one is gone, unreadable, or nothing could be done', async () => {
    const opened = [
      () => respond(410, { detail: 'draft filed' }),
      () => respond(200, anaOpened({ format: 99 })),
      () => respond(500, {}),
    ];
    stubApi({
      permissions: WORKER,
      get: {
        [LIST]: lists([ANA]),
        [`${LIST}/${key(1)}`]: () => (opened.shift() ?? (() => respond(500, {})))(),
      },
    });
    renderApp('/apply/unfinished');
    await screen.findByRole('table');
    for (const said of [
      'That application was already filed or thrown away.',
      "This version of the form can't open that saved application.",
      'Something went wrong and nothing changed. Try again.',
    ]) {
      await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
      expect(await screen.findByText(said)).toBeInTheDocument();
    }
  });

  it('copies the link that hands one over to a colleague', async () => {
    const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error());
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    stubApi({ permissions: WORKER, get: { [LIST]: lists([ANA]) } });
    renderApp('/apply/unfinished');
    await screen.findByRole('table');
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Copy its link' }));
    expect(
      await screen.findByText(
        'The link is copied. Give it only to a colleague who will finish this application: with it, they can open it.',
      ),
    ).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/apply/unfinished/${key(1)}`);
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Copy its link' }));
    expect(
      await screen.findByText('Something went wrong and nothing changed. Try again.'),
    ).toBeInTheDocument();
  });

  it('shows the one a colleague handed over by its link, first', async () => {
    const { reads } = stubApi({
      permissions: WORKER,
      get: {
        [LIST]: lists([BLANK], [BLANK]),
        [`${LIST}/${key(1)}`]: () => respond(200, anaOpened()),
      },
    });
    const { container } = renderApp(`/apply/unfinished/${key(1)}`);
    await screen.findByRole('rowheader', { name: /^Ana/ });
    const [, ana, blank] = screen.getAllByRole('row');
    expect(ana).toHaveTextContent(/^Ana Prueba, Luis PruebaSeveral programs/);
    expect(blank).toHaveTextContent(/^No name yet/);
    expect(await axeViolations(container)).toEqual([]);
    expect(reads()).toContain(`/api${LIST}/${key(1)}`);
    await userEvent.click(row(/^Ana/).getByRole('button', { name: 'Finish it' }));
    expect(await step('Step 1 of 8: People')).toBeInTheDocument();
    expect(screen.getByDisplayValue('Luis')).toBeInTheDocument();
  });

  it('lists it once when the one handed over is already on the list', async () => {
    stubApi({
      permissions: WORKER,
      get: { [LIST]: lists([ANA]), [`${LIST}/${key(1)}`]: () => respond(200, anaOpened()) },
    });
    renderApp(`/apply/unfinished/${key(1)}`);
    await screen.findByRole('rowheader', { name: /^Ana/ });
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('says when the one handed over is gone, and lists the rest', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [LIST]: lists([BLANK]),
        [`${LIST}/${key(1)}`]: () => respond(410, { detail: 'draft filed' }),
      },
    });
    renderApp(`/apply/unfinished/${key(1)}`);
    expect(
      await screen.findByText('That application was already filed or thrown away.'),
    ).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(2);
    cleanup();
    stubApi({
      permissions: WORKER,
      get: { [LIST]: lists([BLANK]), [`${LIST}/${key(1)}`]: () => respond(500, {}) },
    });
    renderApp(`/apply/unfinished/${key(1)}`);
    await screen.findByRole('rowheader', { name: 'No name yet' });
    expect(screen.getAllByRole('row')).toHaveLength(2);
  });

  it('says when there are none, or they cannot be read', async () => {
    stubApi({ permissions: WORKER, get: { [LIST]: lists([]) } });
    renderApp('/apply/unfinished');
    expect(
      await screen.findByText('No application is waiting to be finished.'),
    ).toBeInTheDocument();
    cleanup();
    stubApi({ permissions: WORKER, get: { [LIST]: () => respond(500, {}) } });
    renderApp('/apply/unfinished');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The unfinished applications could not be loaded.',
    );
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: WORKER, get: { [LIST]: lists([ANA, BLANK]) } });
    renderApp('/apply/unfinished');
    await screen.findByRole('table');
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Solicitudes sin terminar');
    expect(screen.getAllByRole('row')[2]).toHaveTextContent(
      /^Sin nombre todavíaSNAPTodavía no se ingresó.*, por usted/,
    );
  });

  it('is only for those who enter applications', async () => {
    stubApi();
    renderApp('/apply/unfinished', fakeManager());
    expect(
      await screen.findByText(/^Sign in to see the applications saved to finish later/),
    ).toBeInTheDocument();
    cleanup();
    stubApi({ permissions: ['profile:read', 'person:read'] });
    renderApp('/apply/unfinished');
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot enter applications/);
  });
});
