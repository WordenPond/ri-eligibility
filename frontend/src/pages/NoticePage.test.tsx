import { act, cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { DECISION_ID, notice } from '../test/decisions';
import { ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const DECISION = `/determinations/${DECISION_ID}`;
const PATH = `${DECISION}/notice`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const stub = (answer?: () => Promise<unknown>) =>
  stubApi({
    permissions: WORKER,
    get: Object.fromEntries(
      ['en', 'es'].map((language) => [
        `/v1${PATH}?language=${language}`,
        answer ?? (() => respond(200, notice(language))),
      ]),
    ),
  });

describe('the notice', () => {
  it('shows all of it, first of all that it is not official', async () => {
    stub();
    const { container } = renderApp(PATH);
    const article = await screen.findByRole('article');
    expect(article).toHaveTextContent(/^Not official \(en\)Not reviewed \(en\)December 13, 2026/);
    expect(within(article).getByRole('heading', { level: 2 })).toHaveTextContent(/^Title \(en\)$/);
    for (const text of [
      'Amounts (en)A passage with lines',
      'Each month$668',
      'A passage with items',
      'Luis Prueba',
      'SNAP office: 401-555-0100',
      'Free legal help: Example Legal Aid (fictional), 401-555-0101',
    ])
      expect(article).toHaveTextContent(text);
    expect(screen.getByRole('link', { name: 'Back to the decision' })).toHaveAttribute(
      'href',
      DECISION,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('starts in the language of the page, and can be read in the other one', async () => {
    await i18n.changeLanguage('es');
    const { reads } = stub();
    const { container } = renderApp(PATH);
    expect(await screen.findByText('Title (es)')).toBeInTheDocument();
    expect(screen.getByText('13 de diciembre de 2026')).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Idioma del aviso'), 'en');
    const article = (await screen.findByText('Title (en)')).closest('article');
    expect(article).toHaveAttribute('lang', 'en');
    expect(article).toHaveTextContent('December 13, 2026');
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Aviso para el hogar');
    expect(reads()).toEqual(['es', 'en'].map((language) => `/api/v1${PATH}?language=${language}`));
    expect(await axeViolations(container)).toEqual([]);
  });

  it('marks the notice of a demo in the language of the notice', async () => {
    stubApi({
      demo: true,
      permissions: WORKER,
      get: Object.fromEntries(
        ['en', 'es'].map((language) => [
          `/v1${PATH}?language=${language}`,
          () => respond(200, notice(language, true)),
        ]),
      ),
    });
    const { container } = renderApp(PATH);
    const title = () => within(screen.getByRole('article')).getByRole('heading', { level: 2 });
    await screen.findByRole('article');
    expect(title()).toHaveTextContent('DEMO MODE Title (en)');
    await userEvent.selectOptions(screen.getByLabelText('Language of the notice'), 'es');
    await screen.findByText('Title (es)');
    expect(title()).toHaveTextContent('MODO DEMO Title (es)');
    expect(screen.getByRole('complementary')).toHaveTextContent(/^DEMO MODE\./);
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    ['not_decided', 'because the application is not decided'],
    ['changes_benefits', 'An earlier decision approved other benefits'],
    ['name_missing', 'had no name on record'],
    ['parameters_not_reviewed', 'nobody had reviewed one of the figures'],
    ['parameters_missing', 'was not on record'],
    ['not_a_snap_decision', 'There is no notice of this decision.'],
  ])('explains why there is none: %s', async (type, message) => {
    stub(() => respond(409, { detail: [{ type, loc: [], msg: 'English' }] }));
    const { container } = renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    ['an unknown number', () => respond(404, {}), 'There is no decision with this number.'],
    ['a malformed number', () => respond(422, {}), 'There is no decision with this number.'],
    ['a server error', () => respond(500, {}), 'The notice could not be loaded.'],
    ['no answer', () => Promise.reject(new TypeError('x')), 'The notice could not be loaded.'],
  ])('explains %s', async (_, answer, message) => {
    stub(answer);
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('is only for those who may see decisions', async () => {
    const { reads } = stubApi({ permissions: ASSISTER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your account cannot see decisions');
    expect(reads()).toEqual([]);
  });

  it('is gone once the session ends', async () => {
    stub();
    const { manager } = renderApp(PATH);
    await screen.findByRole('article');
    act(() => manager.emitUnloaded());
    await waitFor(() => expect(screen.queryByRole('article')).not.toBeInTheDocument());
    expect(screen.getByRole('main')).not.toHaveTextContent('Prueba');
  });
});
