import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { fakeManager } from '../test/fakeAuth';
import {
  button,
  click,
  fillPerson,
  group,
  nobodyKnows,
  renderApp,
  respond,
  stubApi,
} from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const step = (name: string) => screen.findByRole('heading', { level: 2, name });
const select = (label: string | RegExp, option: string, within_ = within(document.body)) =>
  userEvent.selectOptions(within_.getByLabelText(label), option);
const answer = (question: RegExp, name: string, within_ = within(document.body)) =>
  userEvent.click(
    within(within_.getByRole('radiogroup', { name: question })).getByRole('radio', { name }),
  );
const WORKER = ['profile:read', 'person:read', 'person:write', 'determination:create'];
const id = (n: number) => `00000000-0000-4000-8000-00000000042${n}`;
const filed = (kind: string, n: number, waiting: unknown[] = []) => ({
  ...{ kind, application_id: id(n), applicant: id(9), people: [id(9)], waiting },
});
const later = (...loc: (string | number)[]) => ({
  ...{ type: 'not_taken_yet', loc: ['body', ...loc], msg: 'Not yet' },
});
const FILED = (...applications: unknown[]) =>
  respond(201, { filing_id: id(0), people: [{ ref: 'p1', person_id: id(9) }], applications });

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('one application for several programs', () => {
  it('asks a signed-out visitor to sign in', async () => {
    stubApi();
    renderApp('/apply', fakeManager());
    expect(
      await screen.findByText(/^Sign in to enter an application for several programs/),
    ).toBeInTheDocument();
  });

  it('files a couple and says what each program waits on', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () =>
        FILED(
          filed('magi', 1, [later('income', 0, 'type')]),
          filed('msp', 2, [later('resources', 0, 'owners')]),
          filed('ead', 3),
        ),
    });
    const { container } = renderApp('/apply');
    const accessible = async () => expect(await axeViolations(container)).toEqual([]);

    await step('Step 1 of 8: People');
    fireEvent.change(screen.getByLabelText('Date of application'), {
      target: { value: '2026-11-03' },
    });
    await fillPerson(1, { given: 'Ana', born: '1950-01-02' });
    await click('Add another person');
    await fillPerson(2, { given: 'Luis', born: '1990-03-04', status: 'refugee' });
    await click('Next');

    await step('Step 2 of 8: Programs');
    await accessible();
    await click('Next');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Does the household ask for SNAP?: Answer this question.',
    );
    await answer(/ask for SNAP/, 'No');
    await click('Next');
    expect(screen.getByRole('alert')).toHaveTextContent(/Choose SNAP, or at least one kind/);
    await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(EAD\)/));
    await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(MSP\)/));
    expect(screen.queryByRole('group', { name: 'Is anyone pregnant?' })).toBeNull();
    const luis = group('Luis Prueba asks for').getByLabelText(/\(MAGI\)/);
    await userEvent.click(luis);
    await userEvent.click(luis);
    expect(luis).not.toBeChecked();
    await userEvent.click(luis);
    await userEvent.click(group('Is anyone pregnant?').getByLabelText('Luis Prueba'));
    await accessible();
    await click('Next');

    await step('Step 3 of 9: Relationships');
    await click('Add a relationship');
    let g = group('Relationship 1');
    await select('What is the relationship?', 'Brothers or sisters', g);
    await select('First brother or sister', 'Ana Prueba', g);
    await select('Second brother or sister', 'Luis Prueba', g);
    expect(g.getByText('Ana Prueba and Luis Prueba are brothers or sisters.')).toBeInTheDocument();
    await select('What is the relationship?', 'Married to each other', g);
    await click('Next');

    await step('Step 4 of 9: Living and eating together');
    expect(screen.queryByText(/buy food/)).toBeNull(); // only SNAP asks
    await answer(/live in the same home/, 'Yes');
    await click('Next');

    await step('Step 5 of 9: Income');
    expect(screen.getByText(/still filed and keeps its date/)).toBeInTheDocument();
    await click('Add income');
    g = group('Income 1');
    await select('Who receives it?', 'Luis Prueba', g);
    await select('Type of income', 'Self-employment', g);
    await userEvent.type(g.getByLabelText(/^Amount each time/), '500');
    await select('How often is it received?', 'Every month', g);
    await userEvent.type(g.getByLabelText(/^Business expenses/), '20');
    await accessible();
    await click('Next');

    await step('Step 6 of 9: Resources');
    await click('Add a resource');
    g = group('Resource 1');
    await select('Type of resource', 'Vehicle', g);
    expect(g.queryByLabelText('Is it licensed?')).toBeNull(); // only SNAP asks
    await userEvent.type(g.getByLabelText('Value today'), '9000');
    await userEvent.type(g.getByLabelText('What is still owed on it?'), '1000');
    await select('Who owns it?', 'Ana Prueba', g);
    await select('Who else owns it?', 'Luis Prueba', g);
    await accessible();
    await click('Next');

    await step('Step 7 of 9: About each person');
    const [ana, partner] = [group('Ana Prueba'), group('Luis Prueba')];
    await userEvent.type(ana.getByLabelText('Social Security number'), '900-12-3456');
    await select(/expect to file a tax return/, 'Yes, jointly with their spouse', ana);
    await select('Whom do they file with?', 'Luis Prueba', ana);
    await select(/Medicare Part A/, 'Yes, without paying a premium', ana);
    await answer(/Medicare Part B/, 'Yes', ana);
    await answer(/only for immunosuppressive/, 'No', ana);
    await select('Found disabled by', 'Social Security (SSA)', ana);
    await answer(/applied for Extra Help/, 'No', ana);
    await answer(/veteran or on active duty/, "I don't know", partner);
    await userEvent.type(partner.getByLabelText('When is the baby due?'), '2027-02-03');
    await select('How many babies are expected?', '2', partner);
    await select(/expect to file a tax return/, "I don't know", partner);
    await answer(/American Indian or Alaska Native/, 'No', partner);
    await select(/Medicare Part A/, "I don't know", partner);
    await answer(/Medicare Part B/, "I don't know", partner);
    // The voluntary questions (#50): nobody has to answer, and what is left empty is not sent.
    expect(ana.getAllByText(/You don't have to answer/).length).toBeGreaterThan(0);
    await userEvent.type(ana.getByLabelText('Telephone number'), '401 555 0123');
    await select('What kind of number is it?', 'Cell', ana);
    await select('What sex were they assigned at birth?', 'Female', ana);
    await userEvent.click(ana.getByLabelText('Puerto Rican'));
    await answer(/difficulty walking or climbing stairs/, 'Yes', partner);
    await accessible();
    await click('Next');

    await step('Step 8 of 9: Authorized representatives');
    expect(screen.getByText('No representatives entered.')).toBeInTheDocument();
    expect(screen.getByText(/^Optional\. Someone the person names/)).toBeInTheDocument();
    expect(screen.queryByText(/intake\.intro/)).toBeNull();
    await click('Next');

    await step('Step 9 of 9: Review and submit');
    const main = screen.getByRole('main');
    for (const text of [
      'Does the household ask for SNAP? No',
      /Luis Prueba: Medicaid for children, .*\(MAGI\)\. Pregnant\./,
      'Luis Prueba: Self-employment, $500 (Every month). Business expenses: $20',
      'Vehicle, $9,000, owned by Ana Prueba, Luis Prueba. Still owed: $1,000',
      'Social Security number Given',
      'Whom do they file with? Luis Prueba',
      'When is the baby due? February 3, 2027',
      'How many babies are expected? 2',
      'Found blind by No finding',
      'Telephone number 401 555 0123',
      'What kind of number is it? Cell',
      'What sex were they assigned at birth? Female',
      'Choose all that apply. Puerto Rican',
      'Do they have serious difficulty walking or climbing stairs? Yes',
    ]) {
      expect(main).toHaveTextContent(text);
    }
    expect(main).not.toHaveTextContent('900');
    expect(main).not.toHaveTextContent('What is their race?'); // left empty, so not shown
    await accessible();
    await click('Submit application');

    expect(await step('Applications recorded')).toHaveFocus();
    const [post] = posts();
    expect(post?.url).toBe('/api/v1/applications');
    expect(post?.body).toMatchObject({
      application_date: '2026-11-03',
      relationships: [{ kind: 'spouse', a: 'p1', b: 'p2' }],
      people: [
        {
          applying_for: ['ead', 'msp'],
          ssn: '900123456',
          files_jointly_with: 'p2',
          phone: { number: '4015550123', kind: 'cell' },
          sex_at_birth: 'female',
          race_ethnicity: { ethnicity: ['puerto_rican'] },
        },
        {
          applying_for: ['magi'],
          pregnancy: { due_date: '2027-02-03', expected: 2 },
          disability_questions: { walking: true },
        },
      ],
      resources: [{ type: 'vehicle', value: '9000', owed: '1000', owners: ['p1', 'p2'] }],
    });
    const sent = post?.body.people as Record<string, unknown>[];
    expect(sent[0]).not.toHaveProperty('disability_questions');
    expect(sent[1]).not.toHaveProperty('phone');
    expect(sent[1]).not.toHaveProperty('sex_at_birth');
    expect(post?.body).not.toHaveProperty('snap');
    expect(main).not.toHaveTextContent('Prueba');
    expect(main).toHaveTextContent("Self-employment: the program can't count this kind yet.");
    expect(main).toHaveTextContent(/Vehicle: the program can't count something owned with anyone/);
    const links = screen.getAllByRole('link', { name: /^Open this application/ });
    expect(links.map((l) => l.getAttribute('href'))).toEqual([
      `/magi/applications/${id(1)}`,
      `/msp/applications/${id(2)}`,
      `/ead/applications/${id(3)}`,
    ]);
    await accessible();

    await click('Enter another application');
    await step('Step 1 of 8: People');
    expect(screen.getByLabelText('First name')).toHaveValue('');
  }, 120_000);

  it('asks SNAP and Medicaid together, each question once', async () => {
    const { posts } = stubApi({
      permissions: ['profile:read', 'person:read', 'person:write'],
      post: () => FILED(filed('snap', 1), filed('magi', 2)),
    });
    renderApp('/apply');
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Next');
    await answer(/ask for SNAP/, 'Yes');
    await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(MAGI\)/));
    await click('Next');
    for (const name of ['Relationships', 'Living and eating together', 'Income', 'Expenses']) {
      await screen.findByRole('heading', { level: 2, name: new RegExp(`of 11: ${name}$`) });
      await click('Next');
    }
    await step('Step 7 of 11: Resources');
    await click('Add a resource');
    const car = group('Resource 1');
    await select('Type of resource', 'Vehicle', car);
    await select('What is it used for?', 'None of these', car);
    await select('Is it licensed?', 'Yes', car);
    await userEvent.type(car.getByLabelText('Value today'), '9000');
    await select('Who owns it?', 'Ana Prueba', car);
    expect(car.queryByLabelText('Who else owns it?')).toBeNull(); // there is nobody else
    await click('Next');
    await step('Step 8 of 11: Home and help received');
    await nobodyKnows();
    await click('Next');
    await step('Step 9 of 11: About each person');
    await nobodyKnows();
    const ana = group('Ana Prueba');
    expect(ana.queryByLabelText('Social Security number')).toBeNull();
    await select(/have a Social Security number/, 'Yes', ana);
    await userEvent.type(ana.getByLabelText('Social Security number'), '900');
    await click('Next');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Enter all nine digits, or leave it empty.',
    );
    await userEvent.clear(ana.getByLabelText('Social Security number'));
    await click('Next');
    await step('Step 10 of 11: Authorized representatives');
    await click('Next');
    await step('Step 11 of 11: Review and submit');
    expect(screen.getByRole('main')).toHaveTextContent('Social Security number Not known yet');
    await click('Submit application');
    await step('Applications recorded');
    const [post] = posts();
    expect(post?.body).toMatchObject({
      people: [{ applying_for: ['magi'], citizenship_status: 'us_citizen' }],
      resources: [{ type: 'vehicle', use: 'none', licensed: true, owners: ['p1'] }],
      snap: { purchase_and_prepare_together: [['p1']], expenses: [] },
    });
    // An assister files, and decides nothing.
    expect(screen.queryByRole('link', { name: /^Open this application/ })).toBeNull();
    // What the page says is true: the numbers are still here after going elsewhere and back.
    expect(screen.getByRole('main')).toHaveTextContent(/stay on this page only until you enter/);
    await userEvent.click(screen.getByRole('link', { name: 'New SNAP application' }));
    await userEvent.click(
      screen.getByRole('link', { name: 'New application for several programs' }),
    );
    await step('Applications recorded');
    expect(screen.getByRole('main')).toHaveTextContent(id(2));
  }, 60_000);

  it('puts what the API refuses at its field, and keeps the answers', async () => {
    const refused = { type: 'several_spouses', loc: ['body', 'people', 0, 'applying_for'] };
    stubApi({ post: () => respond(422, { detail: [{ ...refused, msg: 'Only one spouse' }] }) });
    renderApp('/apply');
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Ana', born: '1950-01-02' });
    await click('Next');
    await answer(/ask for SNAP/, 'No');
    await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(EAD\)/));
    for (let i = 0; i < 7; i += 1) await click('Next');
    await step('Step 9 of 9: Review and submit');
    await click('Submit application');
    const link = await screen.findByRole('link', { name: /Person 1, What this person asks for/ });
    await userEvent.click(link);
    await step('Step 2 of 9: Programs');
    expect(group('Ana Prueba asks for').getByLabelText(/\(MAGI\)/)).toHaveFocus();
    // In the summary, and at the field.
    expect(screen.getAllByText('Only one spouse')).toHaveLength(2);
  });

  it('names an authorized representative, within what the law allows', async () => {
    const { posts } = stubApi({ permissions: WORKER, post: () => FILED(filed('ead', 1)) });
    const { container } = renderApp('/apply');
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Ana', born: '1950-01-02' });
    await click('Next');
    await answer(/ask for SNAP/, 'No');
    await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(EAD\)/));
    for (let i = 0; i < 6; i += 1) await click('Next');
    await step('Step 8 of 9: Authorized representatives');
    await click('Add a representative');
    const rep = group('Representative 1');
    await select('Whom do they act for?', 'Ana Prueba', rep);
    await select('For which program?', 'Medicaid', rep);
    await userEvent.type(rep.getByLabelText("Representative's name"), 'Rowan Example');
    await select('Why they may act', 'Power of attorney', rep);
    await userEvent.type(rep.getByLabelText('Date signed or shown'), '2025-06-01');
    await userEvent.click(rep.getByLabelText(/They are a provider/));
    await userEvent.type(rep.getByLabelText('ZIP code'), '029');
    await click('Next');
    const alert = screen.getByRole('alert');
    for (const text of [
      'Choose at least one thing they may do.',
      /has to affirm they will keep information confidential/,
      'Enter the five digits of the ZIP code.',
    ]) {
      expect(within(alert).getAllByText(text, { exact: false }).length).toBeGreaterThan(0);
    }
    await userEvent.click(rep.getByLabelText('Get copies of notices'));
    await userEvent.click(rep.getByLabelText(/affirmed they will keep information/));
    await userEvent.clear(rep.getByLabelText('ZIP code'));
    expect(await axeViolations(container)).toEqual([]);
    await click('Next');
    await step('Step 9 of 9: Review and submit');
    expect(screen.getByRole('main')).toHaveTextContent(
      'Rowan Example acts for Ana Prueba (Medicaid): Power of attorney, from June 1, 2025. Get copies of notices',
    );
    // Who signed what the worker is entering: left open, or complete.
    await userEvent.selectOptions(screen.getByLabelText('Who signed?'), 'representative');
    expect(screen.getByLabelText(/^Name of the person/)).toHaveValue('Rowan Example');
    await click('Submit application');
    expect(screen.getByRole('alert')).toHaveTextContent('How did they sign?');
    await userEvent.click(screen.getByLabelText('By telephone, recorded'));
    await userEvent.type(screen.getByLabelText('Date signed'), '2026-11-03');
    expect(await axeViolations(container)).toEqual([]);
    await click('Submit application');
    await step('Applications recorded');
    const [post] = posts();
    expect(post?.body.signed).toEqual({
      signed_as: 'representative',
      name: 'Rowan Example',
      method: 'telephone',
      signed_on: '2026-11-03',
    });
    expect(post?.body.representatives).toEqual([
      {
        person: 'p1',
        program: 'medicaid',
        name: 'Rowan Example',
        basis: 'power_of_attorney',
        signed_on: '2025-06-01',
        sign_application: false,
        renewals: false,
        notices: true,
        all_matters: false,
        provider_or_staff: true,
        confidentiality_affirmed: true,
      },
    ]);
  });

  it('keeps a SNAP representative for the applicant only, and refuses one disqualified', async () => {
    stubApi({ permissions: WORKER });
    renderApp('/apply');
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Next');
    await answer(/ask for SNAP/, 'Yes');
    await click('Next');
    for (const name of ['Relationships', 'Living and eating together', 'Income', 'Expenses']) {
      await screen.findByRole('heading', { level: 2, name: new RegExp(`of 11: ${name}$`) });
      await click('Next');
    }
    await click('Next');
    await nobodyKnows();
    await click('Next');
    await nobodyKnows();
    await click('Next');
    await step('Step 10 of 11: Authorized representatives');
    await click('Add a representative');
    const rep = group('Representative 1');
    expect(within(rep.getByLabelText('For which program?')).queryByText('Medicaid')).toBeNull();
    await select('Whom do they act for?', 'Ana Prueba', rep);
    await select('For which program?', 'SNAP', rep);
    await userEvent.type(rep.getByLabelText("Representative's name"), 'Sky Example');
    await select('Why they may act', 'Named in a signed designation', rep);
    await userEvent.type(rep.getByLabelText('Date signed or shown'), '2025-06-01');
    await userEvent.click(rep.getByLabelText('Get benefits for the household'));
    await userEvent.click(rep.getByLabelText(/work for the agency/));
    await userEvent.click(rep.getByLabelText(/disqualified from SNAP for fraud/));
    await click('Next');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent(/written approval/);
    expect(alert).toHaveTextContent(/can't be a representative while it lasts/);
  });

  it('keeps its draft apart from the SNAP form, and is in Spanish', async () => {
    stubApi();
    await i18n.changeLanguage('es');
    const { container } = renderApp('/apply');
    await step('Paso 1 de 8: Personas');
    await userEvent.type(screen.getByLabelText('Nombre'), 'Ana');
    await userEvent.click(screen.getByRole('link', { name: 'Nueva solicitud de SNAP' }));
    await step('Paso 1 de 9: Personas');
    expect(screen.getByLabelText('Nombre')).toHaveValue('');
    await userEvent.click(
      screen.getByRole('link', { name: 'Nueva solicitud para varios programas' }),
    );
    expect(screen.getByLabelText('Nombre')).toHaveValue('Ana');
    expect(button('Siguiente')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });
});
