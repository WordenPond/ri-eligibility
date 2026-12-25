/** Asking the electronic sources about a SNAP application (#43), on its answers and proof. */
import { act, cleanup, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { record, RECORDS, stubAnswers } from '../test/answers';
import { APPLICATION_ID, button, click, renderApp, respond } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/snap/applications/${APPLICATION_ID}/answers`;
const INCOME = 'Ask about income (wages and benefits)';
const STATUS = 'Ask about citizenship and immigration status';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

async function open(
  answer: () => Promise<unknown>,
  records: Parameters<typeof stubAnswers>[0] = {},
) {
  const stubbed = stubAnswers({ answers: [answer], ...records });
  const view = renderApp(PATH);
  await screen.findByRole('heading', { level: 2, name: 'On record' });
  return { ...stubbed, ...view };
}
const reread = (reads: () => string[]) => reads().filter((url) => url === `/api${RECORDS}`);
const refusal = (type: string) => () =>
  respond(409, { detail: [{ type, loc: ['path', 'application_id'], msg: 'x' }] });

describe('asking electronic sources about a SNAP application', () => {
  it('says how many were asked about, and shows what was found among the records', async () => {
    const found = record('ssn', { on_file: true, status: null }, { actions: ['answer'] });
    const { posts, reads, container } = await open(
      () => respond(200, { asked: 2, without_ssn: 1 }),
      { records: [[], [found]] },
    );
    expect(screen.queryByText('A number is on file')).toBeNull();
    await click(INCOME);
    expect(await screen.findByText(/^Income: \d/)).toHaveTextContent(
      'Income: 2 people were asked about. 1 person could not be asked about, because no Social Security number is on record. Look at what is on record above, then decide again.',
    );
    expect(screen.getByText('A number is on file')).toBeInTheDocument();
    expect(posts()).toMatchObject([
      { url: `/api/v1/snap/applications/${APPLICATION_ID}/income-check`, body: {} },
    ]);
    expect(reread(reads)).toHaveLength(2);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says what to do about a status that was not confirmed', async () => {
    const { posts } = await open(() => respond(200, { asked: 2, confirmed: 1, without_ssn: 0 }));
    await click(STATUS);
    expect(
      await screen.findByText(/^Citizenship and immigration status: 2 people/),
    ).toHaveTextContent(
      /1 was confirmed\. For a status that was not confirmed, send USCIS Form G-845/,
    );
    expect(posts()[0]?.url).toMatch(/\/status-check$/);
  });

  it.each([
    ['all were confirmed', { asked: 1, confirmed: 1, without_ssn: 0 }],
    ['nobody could be asked about', { asked: 0, confirmed: 0, without_ssn: 1 }],
  ])('says nothing of the form when %s', async (_, counts) => {
    await open(() => respond(200, counts));
    await click(STATUS);
    await screen.findByText(/^Citizenship and immigration status:/);
    expect(screen.queryByText(/G-845/)).toBeNull();
  });

  it.each([
    ['refused', 'Nothing was asked or recorded.'],
    ['being_changed', 'Someone else is recording or deciding this application right now.'],
  ])('says why nothing was recorded, and reads nothing again: %s', async (type, said) => {
    const { reads } = await open(refusal(type));
    await click(INCOME);
    expect(await screen.findByRole('alert')).toHaveTextContent(said);
    expect(screen.queryByText(/^Income: \d/)).toBeNull();
    expect(reread(reads)).toHaveLength(1);
    expect(button(INCOME)).toBeEnabled();
  });

  it('still says it was done when the records cannot be read again', async () => {
    await open(() => respond(200, { asked: 1, without_ssn: 0 }), { records: [[], null] });
    await click(INCOME);
    expect(await screen.findByText(/^Income: 1 person was asked about\./)).toBeInTheDocument();
    expect(screen.getByRole('alert')).toBeInTheDocument(); // the list shown is an earlier one
  });

  it('is in Spanish', async () => {
    await open(() => respond(200, { asked: 1, confirmed: 0, without_ssn: 0 }));
    await act(() => i18n.changeLanguage('es'));
    await click('Consultar ciudadanía y estatus migratorio');
    expect(
      await screen.findByText(/^Ciudadanía y estatus migratorio: se consultó sobre 1 persona/),
    ).toHaveTextContent(/envíe el formulario G-845/);
  });
});
