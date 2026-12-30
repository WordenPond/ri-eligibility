/**
 * The worker's pages for long-term services and supports (#48). They are the pages of the
 * Medicare Savings Programs with another `kind` (Msp*.test.tsx, EadPages.test.tsx), so what is
 * tested here is what LTSS has of its own: its API and words, the patient share and the penalty,
 * the community spouse, and the questions of care, transfers and the share.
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
  LTSS_APPLICATION,
  LTSS_APPLICATION_ID,
  LTSS_APPROVED,
  LTSS_DECISION,
  LTSS_DENIED,
  MSP_SUMMARY,
  ROSA,
} from '../test/ssi';

const API = `/v1/ltss/applications/${LTSS_APPLICATION_ID}`;
const PROGRAM = 'long-term services and supports';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const definition = (term: string) =>
  screen.getByText(term, { selector: 'dt' }).nextElementSibling?.textContent;

describe('an LTSS decision', () => {
  function show(determination: Determination) {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1/determinations/${LTSS_DECISION}`]: () => respond(200, determination),
        [API]: () => respond(200, LTSS_APPLICATION),
        [`${API}/determinations`]: () => respond(200, [decisionSummary(determination, ROSA)]),
        [`/v1/determinations/${LTSS_DECISION}/notice/given`]: () => respond(200, []),
      },
    });
    return renderApp(`/determinations/${LTSS_DECISION}`);
  }

  it('shows the patient share beside an approval', async () => {
    const { container } = show(LTSS_APPROVED);
    await screen.findByText(/can get Medicaid for long-term services and supports for the month/);
    expect(
      screen.getByRole('heading', { level: 1, name: `Decision on ${PROGRAM}` }),
    ).toBeInTheDocument();
    expect(definition('Patient share for the month')).toBe('$1,384.20');
    expect(definition('Countable income for the month')).toBe('$1,500');
    expect(definition('Eligible through')).toBe('November 30, 2027');
    // Nothing carried forward is still a figure.
    expect(definition('Medical expenses carried forward')).toBe('$0');
    expect(screen.queryByText(/after the transfer penalty/)).toBeNull();
    expect(screen.getByRole('link', { name: 'Decide this application again' })).toHaveAttribute(
      'href',
      `/ltss/applications/${LTSS_APPLICATION_ID}`,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when care can be paid after a penalty', async () => {
    show(LTSS_DENIED);
    await screen.findByText(/cannot get Medicaid for long-term services and supports/);
    expect(definition('Long-term care can be paid from, after the transfer penalty')).toBe(
      'March 11, 2027',
    );
    expect(
      screen.getByText(/The month is in the penalty period for transferred assets/),
    ).toHaveTextContent('[LTSS-IN-PENALTY]');
    expect(screen.queryByText('Patient share for the month', { selector: 'dt' })).toBeNull();
  });
});

describe('deciding an LTSS application', () => {
  function open(post: () => Promise<unknown>) {
    const stubbed = stubApi({
      permissions: WORKER,
      post,
      get: {
        [API]: () => respond(200, LTSS_APPLICATION),
        [`${API}/determinations`]: () => respond(200, []),
      },
    });
    const rendered = renderApp(`/ltss/applications/${LTSS_APPLICATION_ID}`);
    return { ...stubbed, ...rendered };
  }

  it('names the community spouse, and says what was granted', async () => {
    const decided: SsiDecided = {
      determinations: [LTSS_APPROVED],
      granted: [
        {
          person_id: ROSA,
          determination_id: LTSS_DECISION,
          eligibility_group: 'ltss',
          start: '2026-11-01',
          end: '2027-12-01',
        },
      ],
    };
    const { posts, container } = open(() => respond(201, decided));
    await screen.findByText(
      /Tomás Prueba, spouse, not applying\. Their income and resources count/,
    );
    await waitFor(() => expect(screen.queryByText(/Loading the decisions/)).toBeNull());
    expect(screen.getByText(/decided only if the application asked for it/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Decide now' }));
    const done = await screen.findByRole('heading', { level: 2, name: 'Just decided' });
    expect(posts()[0]?.url).toBe(`/api${API}/determine`);
    expect(done.parentElement).toHaveTextContent(
      'Rosa Prueba: Medicaid long-term services and supports, from November 1, 2026 through November 30, 2027',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when a cost on record is not monthly', async () => {
    open(() =>
      respond(409, {
        detail: [{ type: 'expense_not_monthly', loc: [], msg: 'A cost that is not monthly' }],
      }),
    );
    await screen.findByText(/Tomás Prueba, spouse, not applying/);
    await waitFor(() => expect(screen.queryByText(/Loading the decisions/)).toBeNull());
    await userEvent.click(screen.getByRole('button', { name: 'Decide now' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "A cost on record isn't monthly, so the patient share can't use it.",
    );
  });
});

describe('finding an LTSS application', () => {
  it('is in the menu, lists LTSS applications and links to the form', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        '/v1/ltss/applications?page=1&page_size=25': () =>
          respond(200, {
            applications: [{ ...MSP_SUMMARY, application_id: LTSS_APPLICATION_ID }],
            page: 1,
            page_size: 25,
            total: 1,
          }),
      },
    });
    renderApp('/');
    await userEvent.click(
      await screen.findByRole('link', { name: 'Medicaid long-term services and supports' }),
    );
    expect(
      await screen.findByRole('heading', { level: 1, name: `Applications for ${PROGRAM}` }),
    ).toBeInTheDocument();
    const row = (await screen.findByText('Rosa Prueba')).closest('tr') as HTMLElement;
    expect(within(row).getByRole('link')).toHaveAttribute(
      'href',
      `/ltss/applications/${LTSS_APPLICATION_ID}`,
    );
    expect(screen.getByRole('link', { name: 'Enter a new application' })).toHaveAttribute(
      'href',
      '/ltss/apply',
    );
  });
});

describe('entering an LTSS application', () => {
  const CREATED = { application_id: LTSS_APPLICATION_ID, people: [] };

  async function open(post = () => respond(201, CREATED)) {
    const stubbed = stubApi({ permissions: WORKER, post });
    const rendered = renderApp('/ltss/apply');
    await screen.findByRole('group', { name: 'Applicant' });
    return { ...stubbed, ...rendered };
  }

  const answer = async (question: string, choice: string, n = 0) => {
    const group = screen.getAllByRole('radiogroup', { name: question })[n] as HTMLElement;
    await userEvent.click(within(group).getByLabelText(choice));
  };
  const type = async (label: string, text: string, n = 0) => {
    const field = screen.getAllByLabelText(label)[n] as HTMLElement;
    await userEvent.clear(field);
    await userEvent.type(field, text);
  };
  const choose = async (label: string, option: string, n = 0) =>
    userEvent.selectOptions(screen.getAllByLabelText(label)[n] as HTMLElement, option);

  async function person(given: string, n: number) {
    await type('First name', given, n);
    await type('Last name', 'Prueba', n);
    await type('Date of birth', '1950-03-14', n);
    if (!n) await choose('Citizenship or immigration status', 'us_citizen');
    await answer('Does this person have a disability?', 'No', n);
  }

  it('records care, the community spouse, a transfer and the patient share', async () => {
    const { posts, container } = await open();
    expect(
      screen.getByRole('heading', { level: 1, name: `New application for ${PROGRAM}` }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Extra Help' })).toBeNull();
    expect(screen.queryByText('Found blind or disabled')).toBeNull();

    await type('Date of application', '2026-11-04');
    await person('Rosa', 0);
    const medicare = screen.getByRole('group', {
      name: "The applicant's Medicare",
    });
    await userEvent.click(within(medicare).getByLabelText('Yes, without paying a premium'));
    await answer('Where will the applicant get care?', 'A nursing facility');
    await answer('Has the State assessed the level of care the applicant needs?', 'Yes');
    await choose('Level of care found', 'highest');

    await answer('Does the applicant have a husband or wife?', 'Yes');
    expect(screen.queryByRole('radiogroup', { name: 'Is the spouse applying too?' })).toBeNull();
    await person('Tomás', 1);
    expect(screen.getAllByLabelText('Citizenship or immigration status')).toHaveLength(1);

    await type('Medical expenses a month', '0');
    await userEvent.click(screen.getByRole('button', { name: 'Add a transfer' }));
    expect(screen.getByLabelText('Who gave it away or sold it?')).toHaveFocus();
    await choose('Who gave it away or sold it?', 'spouse');
    await type('Date', '2025-03-10');
    await type('What it was worth', '30000');
    await choose('Cover from', '2026-09-01');

    await answer('Enter what the patient share needs now?', 'Yes');
    await answer('Does the applicant have Medicaid under section 1619(b)?', 'No');
    await answer('Is there dependent family at home?', 'No');
    await type('Name of the facility', 'Synthetic Manor');
    await type('Date admitted', '2026-10-01');
    await type("The facility's NPI (optional)", '1234567893');
    await userEvent.click(screen.getByRole('button', { name: 'Add an expense' }));
    await choose('Whose cost is it?', 'spouse');
    // Health insurance counts only as the applicant's own.
    expect(
      within(screen.getByLabelText('Type of cost')).queryByRole('option', {
        name: 'Health insurance premium',
      }),
    ).toBeNull();
    await choose('Type of cost', 'rent');
    await type('Amount a month', '1100');
    // A single person's home isn't asked about with a spouse.
    expect(screen.queryByRole('group', { name: "The applicant's home" })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Submit application' }));
    await screen.findByRole('heading', { level: 2, name: 'Application recorded' });
    const [sent] = posts();
    expect(sent?.url).toBe('/api/v1/ltss/applications');
    expect(sent?.body).toMatchObject({
      spouse: 'spouse',
      people: [
        { ref: 'applicant', applying: true },
        { ref: 'spouse', given_name: 'Tomás', applying: false },
      ],
      setting: 'nursing_facility',
      level_of_care: { level: 'highest', assessed_by: 'eohhs', assessed_on: null },
      medicare: { part_a: 'premium_free', part_b: null },
      medical_expenses: '0',
      transfers: [{ by: 'spouse', transferred_on: '2025-03-10', equity_value: '30000' }],
      retroactive_from: '2026-09-01',
      share: {
        facility: { name: 'Synthetic Manor', admitted_on: '2026-10-01', npi: '1234567893' },
        expenses: [{ person: 'spouse', type: 'rent', amount: '1100' }],
        home: null,
      },
    });
  }, 120_000);

  it('says what has to be fixed, in the words of its questions', async () => {
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'Submit application' }));
    const summary = await screen.findByRole('alert');
    for (const text of [
      'Where will the applicant get care?: Answer this question.',
      'Has the State assessed the level of care the applicant needs?: Answer this question.',
      'Does the applicant have a husband or wife?: Answer this question.',
      'Medical expenses a month: Answer this question.',
      'Enter what the patient share needs now?: Answer this question.',
    ])
      expect(within(summary).getByRole('link', { name: text })).toBeInTheDocument();
    await userEvent.click(
      within(summary).getByRole('link', { name: /^Where will the applicant get care\?/ }),
    );
    expect(screen.getByLabelText('A nursing facility')).toHaveFocus();
  });

  it('shows where the API refused an answer', async () => {
    const issue = {
      type: 'date_after_application',
      loc: ['body', 'level_of_care', 'assessed_on'],
      msg: 'Assessed after the application date',
    };
    await open(() => respond(422, { detail: [issue] }));
    await type('Date of application', '2026-11-04');
    await person('Rosa', 0);
    await answer(
      'Where will the applicant get care?',
      'Care at home or in the community, in place of a nursing facility',
    );
    await answer('Has the State assessed the level of care the applicant needs?', 'Yes');
    await choose('Level of care found', 'high');
    await type('Date of the assessment', '2026-11-03');
    await answer('Does the applicant have a husband or wife?', 'No');
    await type('Medical expenses a month', '0');
    await answer('Enter what the patient share needs now?', 'No');
    await userEvent.click(screen.getByRole('button', { name: 'Submit application' }));
    const summary = await screen.findByRole('alert');
    expect(summary).toHaveTextContent(
      'Date of the assessment: The system did not accept this answer.',
    );
    expect(screen.getByLabelText('Date of the assessment')).toHaveAttribute('aria-invalid', 'true');
  });

  it('asks where someone at home lives, and about a single person’s home in a facility', async () => {
    const { posts } = await open();
    await type('Date of application', '2026-11-04');
    await person('Rosa', 0);
    await answer('Has the State assessed the level of care the applicant needs?', 'No');
    await answer('Does the applicant have a husband or wife?', 'No');
    await type('Medical expenses a month', '0');
    await answer('Enter what the patient share needs now?', 'Yes');
    await answer('Does the applicant have Medicaid under section 1619(b)?', 'No');
    await answer('Is there dependent family at home?', 'No');

    // Care at home: where they live, and a double room in assisted living.
    await answer(
      'Where will the applicant get care?',
      'Care at home or in the community, in place of a nursing facility',
    );
    expect(screen.queryByLabelText('Name of the facility')).toBeNull();
    await answer('Where does the applicant live?', 'In assisted living');
    await answer('Does the applicant share a double room?', 'Yes');
    expect(screen.queryByText("The applicant's home")).toBeNull();

    // In a facility, a single person is asked about their home instead.
    await answer('Where will the applicant get care?', 'A long-term care hospital');
    expect(screen.queryByRole('radiogroup', { name: 'Where does the applicant live?' })).toBeNull();
    await answer(
      'Has a doctor certified the applicant is likely to return home within six months?',
      'Yes',
    );
    await type('Guardianship expenses approved by a court', 'ten');

    // Rows with mistakes, named in the summary by their row.
    await userEvent.click(screen.getByRole('button', { name: 'Add a transfer' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add a transfer' }));
    await userEvent.click(screen.getByRole('button', { name: 'Remove Transfer 2' }));
    expect(screen.getByRole('button', { name: 'Add a transfer' })).toHaveFocus();
    await userEvent.click(screen.getByRole('button', { name: 'Add an expense' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add an expense' }));
    await userEvent.click(screen.getByRole('button', { name: 'Remove Expense 2' }));
    expect(screen.getByRole('button', { name: 'Add an expense' })).toHaveFocus();

    await userEvent.click(screen.getByRole('button', { name: 'Submit application' }));
    const summary = await screen.findByRole('alert');
    for (const text of [
      'Transfer 1, Who gave it away or sold it?: Answer this question.',
      'Expense 1, Whose cost is it?: Answer this question.',
      'Guardianship expenses approved by a court: Enter an amount in dollars, such as 1250.50. Use a period for cents.',
      'Did a spouse or dependent live in the home when the applicant was admitted?: Answer this question.',
    ])
      expect(within(summary).getByRole('link', { name: text })).toBeInTheDocument();
    expect(posts()).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Remove Transfer 1' }));
    await userEvent.click(screen.getByRole('button', { name: 'Remove Expense 1' }));
    await type('Guardianship expenses approved by a court', '40');
    await answer(
      'Did a spouse or dependent live in the home when the applicant was admitted?',
      'No',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Submit application' }));
    await screen.findByRole('heading', { level: 2, name: 'Application recorded' });
    expect(posts()[0]?.body).toMatchObject({
      setting: 'long_term_hospital',
      level_of_care: null,
      share: {
        living: null,
        double_room: null,
        special: { guardianship: '40' },
        home: { return_certified: true, someone_at_home: false },
      },
    });
  });

  it('is in Spanish', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: WORKER });
    const { container } = renderApp('/ltss/apply');
    await screen.findByRole('group', { name: 'Solicitante' });
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'Nueva solicitud de servicios y apoyos a largo plazo',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('radiogroup', { name: '¿Dónde recibirá atención el solicitante?' }),
    ).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });
});
