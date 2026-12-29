/** Entering a Medicare Savings Program application (#48). */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { MSP_APPLICATION_ID } from '../test/ssi';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = '/msp/apply';
const CREATED = { application_id: MSP_APPLICATION_ID, people: [] };

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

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
const submit = () => userEvent.click(screen.getByRole('button', { name: 'Submit application' }));

/** The applicant: Rosa, with premium-free Part A and Part B. */
async function fillApplicant(n = 0) {
  await type('First name', n ? 'Tomás' : 'Rosa', n);
  await type('Last name', 'Prueba', n);
  await type('Date of birth', '1955-03-14', n);
  if (!n) await choose('Citizenship or immigration status', 'us_citizen');
  await answer('Does this person have a disability?', 'No', n);
  await answer(
    'Does this person have Medicare Part A (hospital insurance)?',
    'Yes, without paying a premium',
    n,
  );
  await answer('Does this person have Medicare Part B (medical insurance)?', 'Yes', n);
}

async function open(permissions = WORKER, post = () => respond(201, CREATED)) {
  const stubbed = stubApi({ permissions, post });
  const rendered = renderApp(PATH);
  await screen.findByRole('group', { name: 'Applicant' });
  await type('Date of application', '2026-11-04');
  return { ...stubbed, ...rendered };
}

describe('entering a Medicare Savings Program application', () => {
  it('records one person and says what to do next', async () => {
    const { posts, container } = await open();
    expect(await axeViolations(container)).toEqual([]);
    await fillApplicant();
    await answer('Does the applicant live with a husband or wife?', 'No');
    await answer('Has the applicant applied for Extra Help?', 'No');
    await userEvent.selectOptions(screen.getByLabelText('Who signed?'), 'applicant');
    expect(screen.getByLabelText(/^Name of the person/)).toHaveValue('Rosa Prueba');
    await userEvent.click(screen.getByLabelText('By hand, on paper or a copy of it'));
    await submit();
    expect(screen.getByRole('alert')).toHaveTextContent('Date signed:');
    await userEvent.type(screen.getByLabelText('Date signed'), '2026-11-04');
    await submit();
    const done = await screen.findByRole('heading', { level: 2, name: 'Application recorded' });
    expect(done).toHaveFocus();
    expect(screen.getByText(MSP_APPLICATION_ID)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Decide this application' })).toHaveAttribute(
      'href',
      `/msp/applications/${MSP_APPLICATION_ID}`,
    );
    const [sent] = posts();
    expect(sent?.url).toBe('/api/v1/msp/applications');
    expect(sent?.body).toMatchObject({
      application_date: '2026-11-04',
      applicant: 'applicant',
      spouse: null,
      people: [
        {
          ref: 'applicant',
          given_name: 'Rosa',
          applying: true,
          medicare: { part_a: 'premium_free', part_b: true, part_b_immunosuppressive_only: null },
        },
      ],
      income: [],
      resources: [],
      extra_help_filed_on: null,
      signed: {
        signed_as: 'applicant',
        name: 'Rosa Prueba',
        method: 'handwritten',
        signed_on: '2026-11-04',
      },
    });
    expect(await axeViolations(container)).toEqual([]);
    // Another starts empty, with a new key.
    await userEvent.click(screen.getByRole('button', { name: 'Enter another application' }));
    expect(await screen.findByLabelText('First name')).toHaveValue('');
  });

  it('records a couple, their income and what they own together', async () => {
    const { posts } = await open();
    await fillApplicant();
    await answer('Does the applicant live with a husband or wife?', 'Yes');
    await answer('Is the spouse applying too?', 'No');
    expect(screen.getByRole('group', { name: 'Spouse' })).toBeInTheDocument();
    await fillApplicant(1);
    // Nobody asks about the status of a spouse who isn't applying (42 CFR 435.907(e)).
    expect(screen.getAllByLabelText('Citizenship or immigration status')).toHaveLength(1);
    await answer('Does this person have Medicare Part A (hospital insurance)?', 'No', 1);
    await answer('Can this person buy Part A after losing it on going back to work?', 'Yes');

    await userEvent.click(screen.getByRole('button', { name: 'Add income' }));
    expect(screen.getByLabelText('Who receives it?')).toHaveFocus();
    await choose('Who receives it?', 'spouse');
    await choose('Type of income', 'wages');
    await choose('How often is it received?', 'hourly');
    await type('Pay for one hour, before taxes', '18.50');
    await type('Paid hours a week', '20');
    // Income the form doesn't take yet isn't offered.
    const types = within(screen.getByLabelText('Type of income'));
    expect(types.getByRole('option', { name: 'Wages or salary' })).toBeInTheDocument();
    expect(
      within(screen.getByLabelText('Type of income')).queryByRole('option', {
        name: 'Rental income',
      }),
    ).toBeNull();

    await userEvent.click(screen.getByRole('button', { name: 'Add a resource' }));
    await choose('Who owns it?', 'both');
    await choose('Type of resource', 'savings');
    await type('Value today, after debts', '5200');

    await answer('Has the applicant applied for Extra Help?', 'Yes');
    await type('Date of the Extra Help application', '2026-10-01');
    await submit();
    await screen.findByRole('heading', { name: 'Application recorded' });
    const body = posts()[0]?.body as Record<string, unknown>;
    expect(body.spouse).toBe('spouse');
    expect(body.people).toMatchObject([
      { ref: 'applicant', applying: true },
      {
        ref: 'spouse',
        given_name: 'Tomás',
        applying: false,
        medicare: { part_a: 'none', may_buy_part_a_after_work: true },
      },
    ]);
    expect(body.income).toEqual([
      {
        person: 'spouse',
        type: 'wages',
        amount: '18.50',
        frequency: 'hourly',
        hours_per_week: '20',
      },
    ]);
    expect(body.resources).toEqual([
      { owners: ['applicant', 'spouse'], type: 'savings', value: '5200' },
    ]);
    expect(body.extra_help_filed_on).toBe('2026-10-01');
    expect(body.objected_to_msp_application).toBeNull();
  });

  it('removes a row, and focus goes back to adding one', async () => {
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'Add a resource' }));
    await userEvent.click(screen.getByRole('button', { name: 'Remove Resource 1' }));
    expect(screen.getByText('No resources entered.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add a resource' })).toHaveFocus();
  });

  it('says what has to be fixed, and takes the worker to it', async () => {
    const { posts, container } = await open();
    await submit();
    const summary = await screen.findByRole('alert');
    expect(summary).toHaveFocus();
    expect(summary).toHaveTextContent('There is a problem. Fix these answers to continue.');
    await userEvent.click(
      within(summary).getByRole('link', { name: 'Applicant, First name: Answer this question.' }),
    );
    expect(screen.getByLabelText('First name')).toHaveFocus();
    expect(screen.getByLabelText('First name')).toHaveAttribute('aria-invalid', 'true');
    expect(posts()).toEqual([]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows where the API refused an answer, in its own words', async () => {
    const issue = {
      type: 'date_after_application',
      loc: ['body', 'extra_help_filed_on'],
      msg: 'Extra Help applied for after this application',
    };
    await open(WORKER, () => respond(422, { detail: [issue] }));
    await fillApplicant();
    await answer('Does the applicant live with a husband or wife?', 'No');
    await answer('Has the applicant applied for Extra Help?', 'Yes');
    await type('Date of the Extra Help application', '2026-11-03');
    await submit();
    const summary = await screen.findByRole('alert');
    expect(summary).toHaveTextContent(
      'The application was not recorded because some answers were not accepted.',
    );
    expect(summary).toHaveTextContent(
      'Date of the Extra Help application: The system did not accept this answer.',
    );
    expect(within(summary).getByText(issue.msg)).toHaveAttribute('lang', 'en');
    expect(screen.getByLabelText('Date of the Extra Help application')).toHaveAttribute(
      'aria-invalid',
      'true',
    );
  });

  it('says when it was already recorded with other answers', async () => {
    await open(WORKER, () => respond(409, { detail: [] }));
    await fillApplicant();
    await answer('Does the applicant live with a husband or wife?', 'No');
    await answer('Has the applicant applied for Extra Help?', 'No');
    await submit();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This application was already recorded.',
    );
  });

  it('lets an assister file, without the link to decide', async () => {
    await open(ASSISTER);
    await fillApplicant();
    await answer('Does the applicant live with a husband or wife?', 'No');
    await answer('Has the applicant applied for Extra Help?', 'No');
    await submit();
    await screen.findByRole('heading', { name: 'Application recorded' });
    expect(screen.queryByRole('link', { name: 'Decide this application' })).toBeNull();
  });

  it('is only for those who may enter applications', async () => {
    stubApi({ permissions: ['profile:read'] });
    renderApp(PATH);
    expect(await screen.findByText(/Your account cannot enter applications/)).toBeInTheDocument();
  });

  it('is fully in Spanish', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: WORKER });
    const { container } = renderApp(PATH);
    await screen.findByRole('group', { name: 'Solicitante' });
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'Nueva solicitud de los Programas de Ahorros de Medicare',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('radiogroup', {
        name: '¿Esta persona tiene la Parte A de Medicare (seguro de hospital)?',
      }),
    ).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('is linked from the list of applications', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        '/v1/msp/applications?page=1&page_size=25': () =>
          respond(200, { applications: [], page: 1, page_size: 25, total: 0 }),
      },
    });
    renderApp('/msp/applications');
    await userEvent.click(await screen.findByRole('link', { name: 'Enter a new application' }));
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: 'New Medicare Savings Program application',
      }),
    ).toBeInTheDocument();
  });
});
