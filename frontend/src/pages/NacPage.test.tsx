import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { RECORDER } from '../test/answers';
import { ANA, APPLICATION } from '../test/decisions';
import { APPLICATION_ID, ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { MATCH_ID, nac, nacMatch, nacNotice } from '../test/nac';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/snap/applications/${APPLICATION_ID}/nac`;
const APPLICATION_PATH = `/v1/snap/applications/${APPLICATION_ID}`;
const NAC_PATH = `${APPLICATION_PATH}/nac`;
const QUERY_PATH = `${NAC_PATH}/query`;
const matchPath = (suffix: string) => `${NAC_PATH}/people/${ANA}/matches/${MATCH_ID}/${suffix}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const stub = ({
  permissions = RECORDER,
  nacGet = () => respond(200, nac()),
  post = () => respond(200, nac()),
  noticeGet = (language: string) => respond(200, nacNotice(language)),
  withNotice = false,
}: {
  permissions?: string[];
  nacGet?: () => Promise<unknown>;
  post?: () => Promise<unknown>;
  noticeGet?: (language: string) => Promise<unknown>;
  withNotice?: boolean;
} = {}) =>
  stubApi({
    permissions,
    post,
    get: {
      [APPLICATION_PATH]: () => respond(200, APPLICATION),
      [NAC_PATH]: nacGet,
      ...(withNotice && {
        [`${matchPath('notice')}?language=en`]: () => noticeGet('en'),
        [`${matchPath('notice')}?language=es`]: () => noticeGet('es'),
      }),
    },
  });

describe('the National Accuracy Clearinghouse page', () => {
  it('is linked from the decision page, and back again', async () => {
    stub({ nacGet: () => respond(200, nac()) });
    renderApp(`/snap/applications/${APPLICATION_ID}`);
    await userEvent.click(
      await screen.findByRole('link', { name: 'National Accuracy Clearinghouse matches' }),
    );
    expect(
      await screen.findByRole('heading', { level: 1, name: 'National Accuracy Clearinghouse' }),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('link', { name: 'Back to the application' }));
    await screen.findByRole('heading', { level: 1, name: 'Decide a SNAP application' });
  });

  it('shows who was queried when, and who is still waiting on verification', async () => {
    stub({
      nacGet: () =>
        respond(200, {
          people: [
            {
              person_id: ANA,
              event: 'application',
              queried_on: null,
              waiting_for: ['ssn', 'identity'],
              matches: [],
            },
          ],
        }),
    });
    const { container } = renderApp(PATH);
    expect(
      await screen.findByText(/Waiting on the Social Security number, identity/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'Query the National Accuracy Clearinghouse' }),
    ).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('offers to query once everyone queryable is unqueried, and shows the result', async () => {
    let queried = false;
    const { posts } = stub({
      nacGet: () =>
        respond(
          200,
          queried
            ? nac([nacMatch()])
            : {
                people: [
                  {
                    person_id: ANA,
                    event: 'application',
                    queried_on: null,
                    waiting_for: [],
                    matches: [],
                  },
                ],
              },
        ),
      post: () => {
        queried = true;
        return respond(200, nac([nacMatch()]));
      },
    });
    renderApp(PATH);
    const button = await screen.findByRole('button', {
      name: 'Query the National Accuracy Clearinghouse',
    });
    await userEvent.click(button);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ url: `/api${QUERY_PATH}` });
    expect(
      // Benefit months by month, never as the first day of one.
      await screen.findByText('May also have received SNAP benefits elsewhere in November 2026.'),
    ).toBeInTheDocument();
  });

  it('does not offer to query once everyone queryable was queried', async () => {
    stub({ nacGet: () => respond(200, nac()) });
    renderApp(PATH);
    await screen.findByText('Queried on November 5, 2026.');
    expect(
      screen.queryByRole('button', { name: 'Query the National Accuracy Clearinghouse' }),
    ).toBeNull();
  });

  it.each([
    [401, '', 'Your sign-in expired'],
    [403, '', 'not allowed to query'],
    [503, '', 'could not be reached'],
    [500, '', 'could not be completed'],
    [429, 'too_many_queries', 'asked about many people lately'],
  ])('explains a %i when querying fails', async (status, type, message) => {
    stub({
      nacGet: () =>
        respond(200, {
          people: [
            {
              person_id: ANA,
              event: 'application',
              queried_on: null,
              waiting_for: [],
              matches: [],
            },
          ],
        }),
      post: () => respond(status, { detail: type ? [{ type, loc: [], msg: 'English' }] : [] }),
    });
    renderApp(PATH);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Query the National Accuracy Clearinghouse' }),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('shows a match, and that nobody can get SNAP in two places for the same month', async () => {
    stub({ nacGet: () => respond(200, nac([nacMatch({ vulnerable: true })])) });
    const { container } = renderApp(PATH);
    expect(await screen.findByText('Flagged vulnerable by the other State')).toBeInTheDocument();
    expect(screen.getByText(/Found on November 5, 2026/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when there are no matches', async () => {
    stub({ nacGet: () => respond(200, nac()) });
    renderApp(PATH);
    expect(await screen.findByText('No matches found.')).toBeInTheDocument();
  });

  it('records a resolution, then offers to change it', async () => {
    let resolved = false;
    const { posts } = stub({
      nacGet: () =>
        respond(
          200,
          nac([nacMatch(resolved ? { resolution: 'duplicate', resolved_on: '2026-11-10' } : {})]),
        ),
      post: () => {
        resolved = true;
        return respond(
          200,
          nac([nacMatch({ resolution: 'duplicate', resolved_on: '2026-11-10' })]),
        );
      },
    });
    renderApp(PATH);
    await screen.findByText(/Found on November 5, 2026/);
    // Nothing chosen yet: it says so, and sends nothing.
    await userEvent.click(screen.getByRole('button', { name: 'Record the resolution' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Choose whether it is the same person',
    );
    expect(posts()).toHaveLength(0);
    await userEvent.click(
      screen.getByRole('radio', {
        name: 'A duplicate: the person is getting SNAP in both places for the same month',
      }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Record the resolution' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api${matchPath('resolution')}`,
      body: { resolution: 'duplicate', resolved_on: expect.any(String) },
    });
    expect(
      await screen.findByText('Resolved as a duplicate on November 10, 2026.'),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Change the resolution' }));
    expect(screen.getByRole('button', { name: 'Record the resolution' })).toBeInTheDocument();
  });

  it.each([
    [401, '', 'Your sign-in expired'],
    [403, '', 'not allowed to resolve'],
    [422, 'before_query', 'cannot be before the match was found'],
    [422, 'in_future', 'not when it will be'],
    [500, '', 'could not be recorded'],
  ])('explains a %i when resolving fails', async (status, type, message) => {
    stub({
      nacGet: () => respond(200, nac([nacMatch()])),
      post: () => respond(status, { detail: type ? [{ type, loc: [], msg: 'English' }] : [] }),
    });
    renderApp(PATH);
    await screen.findByText(/Found on November 5, 2026/);
    await userEvent.click(screen.getByRole('radio', { name: /^Not a duplicate/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Record the resolution' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('offers the notice only once a match is resolved as a duplicate', async () => {
    stub({
      nacGet: () =>
        respond(200, nac([nacMatch({ resolution: 'not_duplicate', resolved_on: '2026-11-10' })])),
    });
    renderApp(PATH);
    await screen.findByText(/Resolved as not a duplicate/);
    expect(screen.queryByRole('button', { name: 'Read the notice of match results' })).toBeNull();
  });

  it('reads the notice of match results and records it as given', async () => {
    let given = false;
    stub({
      nacGet: () =>
        respond(
          200,
          nac([
            nacMatch({
              resolution: 'duplicate',
              resolved_on: '2026-11-10',
              notice_given_on: given ? '2026-11-12' : null,
            }),
          ]),
        ),
      noticeGet: (language) =>
        respond(200, {
          ...nacNotice(language, { given }),
          sections: [
            {
              id: 'found',
              heading: `What we found (${language})`,
              passages: [
                {
                  text: `Found text (${language})`,
                  items: ['Ana Prueba'],
                  lines: [],
                  sources: [],
                },
              ],
            },
          ],
        }),
      withNotice: true,
      post: () => {
        given = true;
        return respond(
          200,
          nac([
            nacMatch({
              resolution: 'duplicate',
              resolved_on: '2026-11-10',
              notice_given_on: '2026-11-12',
            }),
          ]),
        );
      },
    });
    const { container } = renderApp(PATH);
    await screen.findByText(/Resolved as a duplicate/);
    await userEvent.click(screen.getByRole('button', { name: 'Read the notice of match results' }));
    expect(await screen.findByRole('article')).toHaveTextContent('Match notice title (en)');
    expect(screen.getByRole('article')).toHaveTextContent('Ana Prueba');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByText('Recorded as given to the household.')).toBeInTheDocument();
    expect(
      await screen.findByText(
        /The household was given the notice of match results on November 12, 2026/,
      ),
    ).toBeInTheDocument();
  });

  it('explains a notice that could not be loaded', async () => {
    stub({
      nacGet: () =>
        respond(200, nac([nacMatch({ resolution: 'duplicate', resolved_on: '2026-11-10' })])),
      noticeGet: () => respond(500, {}),
      withNotice: true,
    });
    renderApp(PATH);
    await screen.findByText(/Resolved as a duplicate/);
    await userEvent.click(screen.getByRole('button', { name: 'Read the notice of match results' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The notice could not be loaded.');
  });

  it('reads the notice in the other language', async () => {
    stub({
      nacGet: () =>
        respond(200, nac([nacMatch({ resolution: 'duplicate', resolved_on: '2026-11-10' })])),
      withNotice: true,
    });
    renderApp(PATH);
    await screen.findByText(/Resolved as a duplicate/);
    await userEvent.click(screen.getByRole('button', { name: 'Read the notice of match results' }));
    await screen.findByText('Match notice title (en)');
    await userEvent.selectOptions(screen.getByLabelText('Language of the notice'), 'es');
    expect(await screen.findByText('Match notice title (es)')).toBeInTheDocument();
  });

  it.each([
    [401, '', 'Your sign-in expired'],
    [403, '', 'not allowed to record'],
    [409, 'already_given', 'already recorded'],
    [409, 'no_notice_needed', 'resolved as not a duplicate'],
    [409, 'name_missing', 'Record the name first'],
    [409, 'figures_not_reviewed', 'nobody has reviewed'],
    [500, '', 'could not be completed'],
  ])('explains a %i %s when recording the notice as given fails', async (status, type, message) => {
    stub({
      nacGet: () =>
        respond(200, nac([nacMatch({ resolution: 'duplicate', resolved_on: '2026-11-10' })])),
      withNotice: true,
      post: () => respond(status, { detail: type ? [{ type, loc: [], msg: 'English' }] : [] }),
    });
    renderApp(PATH);
    await screen.findByText(/Resolved as a duplicate/);
    await userEvent.click(screen.getByRole('button', { name: 'Read the notice of match results' }));
    await screen.findByRole('article');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('is only for those who may record evidence', async () => {
    const { reads } = stub({ permissions: WORKER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your account cannot see National Accuracy Clearinghouse matches',
    );
    expect(reads()).toEqual([]);
    expect(screen.queryByRole('link', { name: 'Back to the application' })).toBeNull();
  });

  it('is signed out', async () => {
    stub({ permissions: ASSISTER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your account cannot see National Accuracy Clearinghouse matches',
    );
  });

  it.each([
    [404, 'There is no application with this number.'],
    [422, 'There is no application with this number.'],
    [500, 'This could not be loaded.'],
  ])('explains an application that could not be loaded (%i)', async (status, message) => {
    stubApi({
      permissions: RECORDER,
      get: { [APPLICATION_PATH]: () => respond(status, {}) },
    });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('explains a NAC that could not be loaded', async () => {
    stub({ nacGet: () => respond(500, {}) });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent('This could not be loaded.');
  });
});
