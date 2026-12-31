/**
 * The worker's pages for MAGI Medicaid (#48). They are the pages of the Medicare Savings Programs
 * (Msp*.test.tsx) with another `kind`, so what is tested here is what MAGI has of its own.
 */
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Determination } from '../lib/determinations';
import type { SsiDecided } from '../lib/ssiApplications';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import {
  decisionSummary,
  MAGI_APPLICATION,
  MAGI_APPLICATION_ID,
  MAGI_APPROVED,
  MAGI_DECISION,
  MAGI_NOT_ENGAGED,
  magiDecision,
  MSP_SUMMARY,
  NICO,
  ROSA,
} from '../test/ssi';

const PATH = `/magi/applications/${MAGI_APPLICATION_ID}`;
const API = `/v1${PATH}`;
const PROGRAM = 'Medicaid for children, parents, pregnant people and adults';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const definition = (term: string) =>
  screen.getByText(term, { selector: 'dt' }).nextElementSibling?.textContent;

describe('a MAGI decision', () => {
  function show(determination: Determination) {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1/determinations/${MAGI_DECISION}`]: () => respond(200, determination),
        [API]: () => respond(200, MAGI_APPLICATION),
        [`${API}/determinations`]: () => respond(200, [decisionSummary(determination, ROSA)]),
        [`/v1/determinations/${MAGI_DECISION}/notice/given`]: () => respond(200, []),
      },
    });
    return renderApp(`/determinations/${MAGI_DECISION}`);
  }

  it('names the coverage group and what still has to be proved', async () => {
    const { container } = show(MAGI_APPROVED);
    await screen.findByText(new RegExp(`Rosa Prueba can get ${PROGRAM}`));
    expect(
      screen.getByRole('heading', { level: 1, name: `Decision on ${PROGRAM}` }),
    ).toBeInTheDocument();
    expect(definition('Coverage group')).toBe('Medicaid for adults 19 to 64');
    expect(definition('Eligible through')).toBe('October 31, 2027');
    expect(definition('Prove citizenship or immigration status by')).toBe('February 6, 2027');
    expect(screen.queryByText('Work or community engagement', { selector: 'dt' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Decide this application again' })).toHaveAttribute(
      'href',
      PATH,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says how work or community engagement was decided, by month', async () => {
    const { container } = show(MAGI_NOT_ENGAGED);
    await screen.findByText(new RegExp(`cannot get ${PROGRAM}`));
    expect(screen.getByText(/does not show enough work/)).toHaveTextContent('[MAGI-CE-NOT-MET]');
    expect(definition('Work or community engagement')).toBe('Not shown');
    expect(definition('Months looked at for it')).toBe('June 2027');
    expect(definition('Answer the notice about it by')).toBe('August 15, 2027');
    const steps = screen.getByRole('region', { name: 'How it was decided' });
    expect(within(steps).getByText('June 2027')).toBeInTheDocument();
    // Hours are no dollars, and days are written as days.
    expect(steps).toHaveTextContent('Enough hours in the month (20 < 80)');
    expect(steps).toHaveTextContent('(August 20, 2027 > August 15, 2027)');
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    ['community_engagement_asked', { community_engagement_asked: true }],
    ['renewal_form_asked', { renewal_form_asked: true, renewal_respond_by: '2027-10-01' }],
  ])('has its notice to give while it waits for an answer: %s', async (_, values) => {
    show(magiDecision('unknown', {}, values));
    const notice = await screen.findByRole('link', { name: 'Read the notice to the person' });
    expect(notice).toHaveAttribute('href', `/determinations/${MAGI_DECISION}/notice`);
  });

  it('has none while it only waits for proof', async () => {
    show(magiDecision('pending_verification', {}, { documents_due: '2026-12-10' }));
    await screen.findByText('December 10, 2026');
    expect(screen.queryByRole('link', { name: 'Read the notice to the person' })).toBeNull();
  });

  it('is in Spanish', async () => {
    await i18n.changeLanguage('es');
    show(MAGI_NOT_ENGAGED);
    await screen.findByText(/no puede recibir Medicaid para menores, padres/);
    expect(definition('Trabajo o participación comunitaria')).toBe('No demostrado');
    expect(definition('Meses que se revisaron para eso')).toBe('junio de 2027');
  });
});

describe('deciding a MAGI application', () => {
  const DECIDED: SsiDecided = {
    determinations: [MAGI_APPROVED, { ...MAGI_APPROVED, determination_id: NICO }],
    granted: [
      {
        person_id: NICO,
        determination_id: NICO,
        eligibility_group: 'child',
        start: '2026-11-01',
        end: '2027-11-01',
      },
    ],
  };
  const stub = (post = () => respond(201, DECIDED)) =>
    stubApi({
      permissions: [...WORKER, 'evidence:record'],
      post,
      get: {
        [API]: () => respond(200, MAGI_APPLICATION),
        [`${API}/determinations`]: () => respond(200, []),
        [`/v1/medicaid/applications/${MAGI_APPLICATION_ID}/delays`]: () =>
          respond(200, { reasons: [], delays: [] }),
      },
    });
  const shown = async () => {
    await screen.findByText(new RegExp(`The rules of ${PROGRAM}`));
    await waitFor(() => expect(screen.queryByText(/Loading/)).toBeNull());
  };

  it('decides everyone applying, whoever they are in the family', async () => {
    const { posts } = stub();
    const { container } = renderApp(PATH);
    await shown();
    expect(screen.getByText('Nico Prueba, also applying')).toBeInTheDocument();
    expect(screen.getByText(/^Tomás Prueba, not applying\. Their income may/)).toBeInTheDocument();
    // Complete when it is filed (#366), so there is nothing to record as asked for.
    expect(screen.queryByRole('heading', { name: /asked for/i })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Decide now' }));
    const done = await screen.findByRole('heading', { level: 2, name: 'Just decided' });
    expect(posts()[0]?.url).toBe(`/api${API}/determine`);
    expect(done.parentElement).toHaveTextContent(
      'Nico Prueba: Medicaid for children under 19, from November 1, 2026 through October 31, 2027',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('offers no month before the application', async () => {
    stub();
    renderApp(PATH);
    await shown();
    const months = within(screen.getByLabelText('Decide for')).getAllByRole('option');
    expect(months[0]).toHaveTextContent('The month of application (November 2026)');
    expect(months[1]).toHaveValue('2026-12-01');
  });

  it('says when income on record cannot be counted', async () => {
    const detail = [{ type: 'income_not_taken', loc: ['path', 'application_id'], msg: 'x' }];
    stub(() => respond(409, { detail }));
    renderApp(PATH);
    await shown();
    await userEvent.click(screen.getByRole('button', { name: 'Decide now' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Some income on record is of a kind',
    );
  });
});

describe('finding a MAGI application', () => {
  it('is in the menu, lists them and links to the form for several programs', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        '/v1/magi/applications?page=1&page_size=25': () =>
          respond(200, {
            applications: [{ ...MSP_SUMMARY, application_id: MAGI_APPLICATION_ID }],
            page: 1,
            page_size: 25,
            total: 1,
          }),
      },
    });
    renderApp('/');
    await userEvent.click(
      screen.getByRole('link', { name: 'Medicaid for children, parents and adults' }),
    );
    expect(
      await screen.findByRole('heading', { level: 1, name: `Applications for ${PROGRAM}` }),
    ).toBeInTheDocument();
    const row = (await screen.findByText('Rosa Prueba')).closest('tr') as HTMLElement;
    expect(within(row).getByRole('link')).toHaveAttribute('href', PATH);
    expect(screen.getByRole('link', { name: 'Enter a new application' })).toHaveAttribute(
      'href',
      '/apply',
    );
  });
});
