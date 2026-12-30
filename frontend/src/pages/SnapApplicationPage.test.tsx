import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { useIntake } from '../intake/useIntake';
import { fakeManager, fakeUser } from '../test/fakeAuth';
import {
  APPLICATION_ID,
  BEFORE_SIGN_IN,
  button,
  click,
  fillPerson,
  fillToReview,
  group,
  nobodyKnows,
  renderForm,
  respond,
  stubApi,
} from '../test/intake';
import { axeViolations, renderWithProviders } from '../test/render';
import { consoleSpies, silentConsole } from '../test/silentConsole';

const step = (name: string) => screen.findByRole('heading', { level: 2, name });

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('who may use the form', () => {
  it('asks a signed-out visitor to sign in and brings them back', async () => {
    const { asked } = stubApi();
    const { manager, container } = renderForm(fakeManager());
    expect(await screen.findByText(/^Sign in to enter a SNAP application/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(
      within(screen.getByRole('main')).getByRole('button', { name: 'Sign in' }),
    );
    expect(manager.signinRedirect).toHaveBeenCalledWith('/snap/apply');
    expect(asked()).toEqual(BEFORE_SIGN_IN);
  });

  it('tells a user without person:write that they cannot enter applications', async () => {
    stubApi({ permissions: ['profile:read', 'policy:manage'] });
    const { container } = renderForm();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your account cannot enter applications.',
    );
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('reports when the account cannot be loaded', async () => {
    stubApi({ meStatus: 500 });
    renderForm();
    expect(screen.getByRole('status')).toHaveTextContent('Loading your account');
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded');
  });

  it('useIntake needs its provider', () => {
    const Orphan = () => <>{useIntake().step}</>;
    consoleSpies.forEach(({ spy }) => spy.mockImplementation(() => undefined));
    // React reports the render error through window.onerror as well as throwing it.
    const quiet = (e: ErrorEvent) => e.preventDefault();
    window.addEventListener('error', quiet);
    expect(() => renderWithProviders(<Orphan />)).toThrow('inside <IntakeProvider>');
    window.removeEventListener('error', quiet);
    consoleSpies.forEach(({ spy }) => spy.mockReset());
  });
});

describe('entering a household', () => {
  it('goes step by step and submits exactly the contract, accessible throughout', async () => {
    const { posts } = stubApi();
    const { container } = renderForm();
    const accessible = async () => expect(await axeViolations(container)).toEqual([]);

    await step('Step 1 of 9: People');
    fireEvent.change(screen.getByLabelText('Date of application'), {
      target: { value: '2026-11-03' },
    });
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Add another person');
    expect(group('Person 2').getByLabelText('First name')).toHaveFocus();
    await fillPerson(2, { given: 'Luis', born: '2015-03-04', disabled: true });
    await click('Add another person');
    await fillPerson(3, { given: 'Rosa', born: '1950-05-06', status: 'refugee' });
    await accessible();
    await click('Next');

    expect(await step('Step 2 of 9: Relationships')).toHaveFocus();
    expect(screen.getByText('No relationships entered.')).toBeInTheDocument();
    await click('Add a relationship');
    let g = group('Relationship 1');
    expect(g.getByLabelText('What is the relationship?')).toHaveFocus();
    await userEvent.selectOptions(g.getByLabelText('What is the relationship?'), 'parent');
    await userEvent.selectOptions(g.getByLabelText('Who is the parent?'), 'Ana Prueba');
    await userEvent.selectOptions(g.getByLabelText('Who is the child?'), 'Luis Prueba');
    expect(g.getByText('Ana Prueba is the parent of Luis Prueba.')).toBeInTheDocument();
    await accessible();
    await click('Next');

    await step('Step 3 of 9: Living and eating together');
    const homes = screen.getByRole('radiogroup', { name: /live in the same home/ });
    await userEvent.click(within(homes).getByRole('radio', { name: 'Yes' }));
    expect(
      screen.getByText('Live together: Ana Prueba, Luis Prueba, Rosa Prueba'),
    ).toBeInTheDocument();
    const meals = screen.getByRole('radiogroup', { name: /buy food and prepare meals/ });
    await userEvent.click(within(meals).getByRole('radio', { name: 'No' }));
    g = group('Which food group is each person in?');
    await userEvent.selectOptions(g.getByLabelText('Ana Prueba'), 'Food group 1');
    await userEvent.selectOptions(g.getByLabelText('Luis Prueba'), 'Food group 1');
    await userEvent.selectOptions(g.getByLabelText('Rosa Prueba'), 'Food group 2');
    expect(screen.getByText('Buys and prepares food separately: Rosa Prueba')).toBeInTheDocument();
    await accessible();
    await click('Next');

    await step('Step 4 of 9: Income');
    await click('Add income');
    g = group('Income 1');
    await userEvent.selectOptions(g.getByLabelText('Who receives it?'), 'Ana Prueba');
    await userEvent.selectOptions(g.getByLabelText('Type of income'), 'Wages or salary');
    await userEvent.type(g.getByLabelText(/^Amount each time/), '$1,250.50');
    const often = g.getByLabelText('How often is it received?');
    await userEvent.selectOptions(often, 'Every two weeks');
    expect(g.queryByLabelText(/hours a week/)).not.toBeInTheDocument();
    await click('Add income');
    g = group('Income 2');
    await userEvent.selectOptions(g.getByLabelText('Who receives it?'), 'Rosa Prueba');
    await userEvent.selectOptions(g.getByLabelText('Type of income'), 'Wages or salary');
    await userEvent.selectOptions(g.getByLabelText('How often is it received?'), 'By the hour');
    const rate = g.getByLabelText(/^Pay for one hour, before taxes/);
    expect(rate).toHaveAccessibleDescription(
      /^For example, 18\.50\..*such as overtime, add them as another/,
    );
    await userEvent.type(rate, '18.50');
    await click('Next');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Income 2, Paid hours a week: Enter hours in a week, more than 0 and at most 168',
    );
    const hours = g.getByLabelText(/^Paid hours a week/);
    expect(hours).toHaveAccessibleDescription(/add up the last four weeks and divide by four/);
    await userEvent.type(hours, '22.5');
    await click('Add income');
    g = group('Income 3');
    await userEvent.selectOptions(g.getByLabelText('Who receives it?'), 'Ana Prueba');
    expect(g.queryByLabelText('Whom is it for?')).not.toBeInTheDocument();
    await userEvent.selectOptions(
      g.getByLabelText('Type of income'),
      'Foster care or guardianship payment',
    );
    const whom = g.getByLabelText('Whom is it for?');
    expect(whom).toHaveAccessibleDescription(/counts only if that person is part of the household/);
    expect(within(whom).queryByRole('option', { name: 'Ana Prueba' })).toBeNull();
    await userEvent.selectOptions(whom, 'Rosa Prueba');
    await userEvent.type(g.getByLabelText(/^Amount each time/), '400');
    await userEvent.selectOptions(g.getByLabelText('How often is it received?'), 'Every month');
    await accessible();
    await click('Next');

    await step('Step 5 of 9: Expenses');
    await click('Add an expense');
    g = group('Expense 1');
    expect(g.queryByRole('option', { name: 'By the hour' })).not.toBeInTheDocument();
    await userEvent.selectOptions(g.getByLabelText('Type of expense'), 'Rent');
    await userEvent.type(g.getByLabelText('Amount each time'), '900');
    await userEvent.selectOptions(g.getByLabelText('How often is it paid?'), 'Every month');
    await userEvent.selectOptions(g.getByLabelText('Who pays it?'), 'Rosa Prueba');
    await accessible();
    await click('Next');

    await step('Step 6 of 9: Resources');
    await click('Add a resource');
    g = group('Resource 1');
    await userEvent.selectOptions(g.getByLabelText('Type of resource'), 'Savings account');
    await userEvent.type(g.getByLabelText('Value today'), '1234567');
    await userEvent.selectOptions(g.getByLabelText('Who owns it?'), 'Ana Prueba');
    await accessible();
    await click('Next');

    await step('Step 7 of 9: Home and help received');
    const choose = (label: string | RegExp, option: string) =>
      userEvent.selectOptions(screen.getByLabelText(label), option);
    const answer = async (question: RegExp, name: string, within_ = within(document.body)) =>
      userEvent.click(
        within(within_.getByRole('radiogroup', { name: question })).getByRole('radio', { name }),
      );
    await choose('Where does the applicant live?', 'In a home');
    await userEvent.type(screen.getByLabelText('Street address'), '100 Synthetic St');
    await userEvent.type(screen.getByLabelText('City or town'), 'Providence');
    await userEvent.type(screen.getByLabelText('State (two letters)'), 'ri');
    await userEvent.type(screen.getByLabelText('ZIP code'), '0290');
    await answer(/help with energy costs/, 'Yes'); // Rosa is 60 or older
    expect(screen.queryByText(/pay for heat or air conditioning/)).not.toBeInTheDocument();
    await answer(/get RI Works/, 'No');
    await click('Next');
    const alert = screen.getByRole('alert');
    expect(within(alert).getAllByRole('link')).toHaveLength(2);
    expect(alert).toHaveTextContent('ZIP code: Enter the five digits of the ZIP code.');
    expect(alert).toHaveTextContent(/seasonal farm work\?: Answer this question\./);
    await userEvent.type(screen.getByLabelText('ZIP code'), '3');
    await answer(/seasonal farm work/, 'No');
    await accessible();
    await click('Next');

    await step('Step 8 of 9: About each person');
    const [ana, luis, rosa] = [group('Ana Prueba'), group('Luis Prueba'), group('Rosa Prueba')];
    // A child and someone of 76 are asked about their number only.
    for (const g of [luis, rosa]) {
      expect(g.getAllByRole('combobox')).toHaveLength(1);
      expect(g.queryByRole('radiogroup')).toBeNull();
    }
    await userEvent.selectOptions(ana.getByLabelText(/Social Security number/), 'Yes');
    await userEvent.selectOptions(
      luis.getByLabelText(/Social Security number/),
      'No, but has applied for one',
    );
    await userEvent.selectOptions(rosa.getByLabelText(/Social Security number/), "I don't know");
    await userEvent.selectOptions(ana.getByLabelText(/study or train/), 'Full time');
    await userEvent.selectOptions(
      ana.getByLabelText('At what level?'),
      'After high school: college, university or training',
    );
    await answer(/work-study/, 'Yes', ana);
    await answer(/on-the-job/, 'No', ana);
    await answer(/place them in school/, "I don't know", ana);
    await answer(/adequate child care/, 'No', ana); // Luis is 11
    await userEvent.type(ana.getByLabelText('Hours of paid work a week'), '30');
    await answer(/keep them from working/, 'No', ana);
    expect(ana.queryByText(/pregnant/)).toBeNull(); // no time limit with a child under 14
    // Of the applicant alone, with what 7 CFR 272.6(g) says the form has to tell them.
    expect(luis.queryByText(/What is their race/)).toBeNull();
    const ethnicity = ana.getByRole('group', { name: /Hispanic, Latino or Spanish origin/ });
    for (const told of [/voluntary/, /not affect whether/, /without regard to race, color, or/])
      expect(ethnicity).toHaveAccessibleDescription(told);
    const races = within(ana.getByRole('group', { name: /What is their race/ }));
    const race = (name: string) => races.getByRole('checkbox', { name });
    await userEvent.click(race('White'));
    await userEvent.click(race('Chose not to say'));
    expect(race('White')).not.toBeChecked();
    await userEvent.click(race('Samoan'));
    await userEvent.click(race('White'));
    expect(race('Chose not to say')).not.toBeChecked();
    await accessible();
    await click('Next');

    await step('Step 9 of 9: Review and submit');
    const main = screen.getByRole('main');
    for (const text of [
      'Date of application: November 3, 2026',
      'Applicant: Ana Prueba',
      'Luis Prueba: born March 4, 2015; U.S. citizen; has a disability',
      'Ana Prueba is the parent of Luis Prueba.',
      'Buy and prepare food together: Ana Prueba, Luis Prueba',
      'Ana Prueba: Wages or salary, $1,250.50 (Every two weeks)',
      'Rosa Prueba: Wages or salary, $18.50 for each hour; paid hours a week: 22.5',
      'Ana Prueba: Foster care or guardianship payment for Rosa Prueba, $400 (Every month)',
      'Rent, $900 (Every month), paid by Rosa Prueba',
      'Savings account, $1,234,567, owned by Ana Prueba',
      'Where does the applicant live? In a home',
      'What is their race? Choose all that apply. White; Samoan',
      'State (two letters) RI',
      'Are they in a work-study program? Yes',
      'Hours of paid work a week 30',
    ]) {
      expect(main).toHaveTextContent(text);
    }
    expect(main).not.toHaveTextContent('Apartment'); // left empty, as there is none
    await accessible();
    expect(posts()).toEqual([]);
    await click('Submit application');

    expect(await step('Application recorded')).toHaveFocus();
    expect(main).toHaveTextContent(`Application number: ${APPLICATION_ID}`);
    expect(main).toHaveTextContent('nothing was sent to the State');
    expect(main).not.toHaveTextContent('Prueba');
    await accessible();

    const person = {
      family_name: 'Prueba',
      citizenship_status: 'us_citizen',
      disabled: false,
      receives_ri_works: false,
    };
    expect(posts()).toEqual([
      {
        url: '/api/v2/snap/applications',
        headers: {
          Accept: 'application/json',
          Authorization: 'Bearer synthetic-access-token',
          'Content-Type': 'application/json',
        },
        body: {
          submission_key: expect.any(String),
          application_date: '2026-11-03',
          applicant: 'p1',
          people: [
            {
              ...person,
              ref: 'p1',
              given_name: 'Ana',
              birth_date: '1990-01-02',
              race_ethnicity: { race: ['white', 'samoan'] },
              student: {
                enrollment: 'full_time',
                level: 'post_secondary',
                work_study: true,
                on_the_job_training: false,
                adequate_child_care: false,
              },
              work: { weekly_hours: '30', unfit: false },
            },
            {
              ...person,
              ref: 'p2',
              given_name: 'Luis',
              birth_date: '2015-03-04',
              disabled: true,
              ssn_status: 'applied',
            },
            {
              ...person,
              ref: 'p3',
              given_name: 'Rosa',
              birth_date: '1950-05-06',
              citizenship_status: 'refugee',
            },
          ],
          relationships: [{ kind: 'parent', a: 'p1', b: 'p2' }],
          living_together: [['p1', 'p2', 'p3']],
          purchase_and_prepare_together: [['p1', 'p2'], ['p3']],
          income: [
            { person: 'p1', type: 'wages', amount: '1250.50', frequency: 'biweekly' },
            {
              person: 'p3',
              type: 'wages',
              amount: '18.50',
              frequency: 'hourly',
              hours_per_week: '22.5',
            },
            {
              person: 'p1',
              type: 'foster_care',
              amount: '400',
              frequency: 'monthly',
              for_person: 'p3',
            },
          ],
          expenses: [{ type: 'rent', amount: '900', frequency: 'monthly', paid_by: 'p3' }],
          resources: [{ owner: 'p1', type: 'savings', value: '1234567' }],
          household: {
            home: {
              living_arrangement: 'private_residence',
              address: {
                line1: '100 Synthetic St',
                city: 'Providence',
                state: 'RI',
                zip5: '02903',
              },
            },
            energy_assistance_received: true,
            farmworker: false,
          },
        },
      },
    ]);

    await click('Enter another application');
    await step('Step 1 of 9: People');
    expect(screen.getByLabelText('First name')).toHaveValue('');
  }, 120_000); // all nine steps in one go: over a minute on a busy machine

  it('can be completed with the keyboard alone', async () => {
    const { posts } = stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    screen.getByLabelText('First name').focus();
    await userEvent.keyboard('Ana{Tab}Prueba{Tab}');
    expect(screen.getByLabelText('Date of birth')).toHaveFocus();
    fireEvent.change(screen.getByLabelText('Date of birth'), { target: { value: '1990-01-02' } });
    await userEvent.tab();
    // jsdom doesn't implement arrow keys on a native select, so choose its value directly.
    expect(screen.getByLabelText('Citizenship or immigration status')).toHaveFocus();
    await userEvent.selectOptions(document.activeElement as HTMLElement, 'us_citizen');
    await userEvent.tab();
    await userEvent.keyboard(' {ArrowRight}');
    expect(screen.getByRole('radio', { name: 'No' })).toBeChecked();
    await userEvent.tab(); // add another person
    await userEvent.tab(); // applicant
    await userEvent.tab();
    expect(button('Next')).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    for (const n of [2, 3, 4, 5, 6, 7, 8]) {
      expect(await screen.findByRole('heading', { level: 2 })).toHaveTextContent(`Step ${n} of 9`);
      if (n > 6) await nobodyKnows();
      button('Next').focus();
      await userEvent.keyboard('{Enter}');
    }
    button('Submit application').focus();
    await userEvent.keyboard('{Enter}');
    await step('Application recorded');
    expect(posts()[0]?.body).toMatchObject({
      living_together: [['p1']],
      purchase_and_prepare_together: [['p1']],
      relationships: [],
      income: [],
    });
  });

  it('is fully in Spanish when Spanish is chosen', async () => {
    stubApi();
    await i18n.changeLanguage('es');
    const { container } = renderForm();
    await step('Paso 1 de 9: Personas');
    expect(screen.getByLabelText('Fecha de nacimiento')).toBeInTheDocument();
    await click('Siguiente');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Persona 1, Nombre: Responda esta pregunta.',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('asks everyone everything when the ages are not known', async () => {
    stubApi({ ages: () => respond(503, {}) });
    renderForm();
    await step('Step 1 of 9: People');
    await fillPerson(1, { given: 'Rosa', born: '1950-05-06' });
    for (let i = 0; i < 6; i += 1) await click('Next');
    expect(screen.getByText(/help with energy costs/)).toBeInTheDocument();
    await nobodyKnows();
    await click('Next');
    expect(screen.getByText(/Are they pregnant/)).toBeInTheDocument();
    expect(screen.getByLabelText(/study or train/)).toBeInTheDocument();
  });

  it('lets the household choose not to give a status, and says the others can still apply', async () => {
    const { posts } = stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    expect(screen.getByText(/everyone else can still apply/)).toBeInTheDocument();
    await fillPerson(1, { given: 'Ana', born: '1990-01-02', status: 'declined' });
    for (let i = 0; i < 6; i += 1) await click('Next');
    await nobodyKnows();
    await click('Next');
    await nobodyKnows();
    await click('Next');
    await step('Step 9 of 9: Review and submit');
    expect(screen.getByRole('main')).toHaveTextContent(
      'Ana Prueba: born January 2, 1990; Does not want to say',
    );
    await click('Submit application');
    await step('Application recorded');
    expect(posts()[0]?.body.people).toMatchObject([{ citizenship_status: 'declined' }]);
  });

  it('keeps what was entered when the language changes', async () => {
    stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    await userEvent.type(screen.getByLabelText('First name'), 'Ana');
    await userEvent.selectOptions(screen.getByLabelText('Language'), 'es');
    expect(screen.getByLabelText('Nombre')).toHaveValue('Ana');
  });
});

describe('relationships', () => {
  async function twoNamed(first: string, second: string) {
    stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    await fillPerson(1, { given: first, born: '1990-01-02' });
    await click('Add another person');
    await fillPerson(2, { given: second, born: '2015-03-04' });
    await click('Next');
    await click('Add a relationship');
    return (value: string) =>
      userEvent.selectOptions(screen.getByLabelText(/relationship\?$/), value);
  }

  it('warns when the parent is not older than the child, and swaps them on request', async () => {
    const kind = await twoNamed('Ana', 'Luis');
    await kind('parent');
    await userEvent.selectOptions(screen.getByLabelText('Who is the parent?'), 'Luis Prueba');
    await userEvent.selectOptions(screen.getByLabelText('Who is the child?'), 'Ana Prueba');
    expect(screen.getByText('Luis Prueba is the parent of Ana Prueba.')).toBeInTheDocument();
    expect(screen.getByText(/Luis Prueba is not older than Ana Prueba/)).toBeInTheDocument();
    await click('Swap these two people');
    expect(screen.getByText('Ana Prueba is the parent of Luis Prueba.')).toBeInTheDocument();
    expect(screen.queryByText(/is not older than/)).not.toBeInTheDocument();
    expect(screen.getByLabelText('Who is the parent?')).toHaveFocus();
  });

  it('names each side of every other kind, and can be removed', async () => {
    const kind = await twoNamed('Ana', 'Luis');
    await kind('parental_control');
    await userEvent.selectOptions(screen.getByLabelText(/^Who is the adult/), 'Ana Prueba');
    await userEvent.selectOptions(screen.getByLabelText(/^Who is the child under/), 'Luis Prueba');
    expect(screen.getByText('Ana Prueba has parental control of Luis Prueba.')).toBeInTheDocument();
    await kind('spouse');
    expect(
      screen.getByText('Ana Prueba and Luis Prueba are married to each other.'),
    ).toBeInTheDocument();
    await click('Remove Relationship 1');
    expect(screen.getByText('No relationships entered.')).toBeInTheDocument();
    expect(button('Add a relationship')).toHaveFocus();
  });

  it('tells apart two people with the same name', async () => {
    const kind = await twoNamed('Ana', 'Ana');
    await kind('parent');
    const parent = screen.getByLabelText('Who is the parent?');
    expect(
      within(parent)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Choose one', 'Ana Prueba (Person 1)', 'Ana Prueba (Person 2)']);
  });
});

describe('errors', () => {
  it('lists missing answers, moves focus there, and links each one to its field', async () => {
    stubApi();
    const { container } = renderForm();
    await step('Step 1 of 9: People');
    await click('Next');
    const summary = screen.getByRole('alert');
    expect(summary).toHaveFocus();
    const link = within(summary).getByRole('link', {
      name: 'Person 1, First name: Answer this question.',
    });
    await userEvent.click(link);
    const input = screen.getByLabelText('First name');
    expect(input).toHaveFocus();
    expect(input).toBeInvalid();
    expect(input).toHaveAccessibleDescription('Answer this question.');
    expect(window.location.hash).toBe('');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('asks again who lives together after a person is added from the review', async () => {
    const { posts } = stubApi();
    renderForm();
    await fillToReview();
    await click('Change: People');
    await click('Add another person');
    await fillPerson(2, { given: 'Luis', born: '2015-03-04' });
    await click('Return to review');
    const summary = screen.getByRole('alert');
    await userEvent.click(within(summary).getByRole('link', { name: /^Living together/ }));
    await step('Step 3 of 9: Living and eating together');
    const homes = screen.getByRole('radiogroup', { name: /live in the same home/ });
    expect(within(homes).getByRole('radio', { name: 'Yes' })).toHaveFocus();
    for (const yes of screen.getAllByRole('radio', { name: 'Yes' })) await userEvent.click(yes);
    await click('Return to review');
    const left = screen.getByRole('alert');
    await userEvent.click(within(left).getByRole('link', { name: /^Person 2, .*Social Security/ }));
    await step('Step 8 of 9: About each person');
    await nobodyKnows();
    await click('Next');
    await step('Step 9 of 9: Review and submit');
    await click('Submit application');
    await step('Application recorded');
    expect(posts()[0]?.body.living_together).toEqual([['p1', 'p2']]);
  });

  it('ties a 422 to the field it is about, without losing anything', async () => {
    const issues = [
      { loc: ['body', 'people', 0, 'birth_date'], msg: 'Date not accepted', input: '1990-01-02' },
      { loc: ['body'], msg: 'Household not accepted' },
    ];
    stubApi({ post: () => respond(422, { detail: issues }) });
    const { container } = renderForm();
    await fillToReview();
    await click('Submit application');
    const summary = await screen.findByRole('alert');
    expect(summary).toHaveFocus();
    expect(summary).toHaveTextContent('some answers were not accepted');
    expect(summary).toHaveTextContent('Household not accepted');
    expect(within(summary).getAllByRole('link')).toHaveLength(1);
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(
      within(summary).getByRole('link', { name: /^Person 1, Date of birth: The system did not/ }),
    );
    const input = screen.getByLabelText('Date of birth');
    expect(input).toHaveFocus();
    expect(input).toHaveValue('1990-01-02');
    expect(input).toHaveAccessibleDescription(/Date not accepted/);
  });

  it.each([
    [401, 'Your sign-in expired, so the application was not recorded.'],
    [403, 'Your account is not allowed to submit this application.'],
    [404, 'The application was not recorded'],
    [409, 'This application was already recorded.'],
    [503, 'We could not reach the server.'],
  ])('explains a %i and keeps the answers', async (status, message) => {
    stubApi({ post: () => respond(status, { detail: 'x' }) });
    renderForm();
    await fillToReview();
    await click('Submit application');
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('main')).toHaveTextContent('Applicant: Ana Prueba');
  });

  it('says a retry is safe when the connection fails, and resends the same key', async () => {
    const { posts } = stubApi({ post: () => Promise.reject(new TypeError('network down')) });
    renderForm();
    await fillToReview();
    await click('Submit application');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Submitting again is safe: it will not record the application twice.',
    );
    await click('Submit application'); // "Try again"
    const keys = posts().map((p) => p.body.submission_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toEqual(keys[1]); // the same draft key on every attempt
    expect(keys[0]).toEqual(expect.any(String));
  });

  it('submits once, however often the button is pressed, and stays put while it waits', async () => {
    let finish: (v: unknown) => void = () => undefined;
    const { posts } = stubApi({ post: () => new Promise((r) => (finish = r)) });
    renderForm();
    await fillToReview();
    await click('Submit application');
    expect(screen.getByRole('status')).toHaveTextContent('Submitting…');
    await click('Submit application');
    await click('Back');
    await click('Change: People');
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Step 9 of 9');
    expect(posts()).toHaveLength(1);
    await act(async () => finish(await respond(201, { application_id: APPLICATION_ID })));
    await step('Application recorded');
  });
});

describe('privacy', () => {
  const unloadBlocked = () =>
    !window.dispatchEvent(new Event('beforeunload', { cancelable: true }));

  it('keeps entered data out of storage, the URL and browser history', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem');
    stubApi();
    renderForm();
    await fillToReview();
    await click('Submit application');
    await step('Application recorded');
    expect(setItem).not.toHaveBeenCalled();
    expect(localStorage).toHaveLength(0);
    expect(sessionStorage).toHaveLength(0);
    expect(document.cookie).toBe('');
    expect(window.location.href).not.toMatch(/Ana|Prueba|1990/);
    setItem.mockRestore();
  });

  it('turns off autocomplete and spellcheck, which can store or send what is typed', async () => {
    stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    for (const name of ['First name', 'Last name', 'Date of birth']) {
      expect(screen.getByLabelText(name)).toHaveAttribute('autocomplete', 'off');
      expect(screen.getByLabelText(name)).toHaveAttribute('spellcheck', 'false');
    }
  });

  it('survives a renewed access token, and submits with the new one', async () => {
    const { posts } = stubApi();
    const { manager } = renderForm();
    await fillToReview();
    act(() => manager.emitLoaded(fakeUser({ access_token: 'renewed-token' })));
    expect(screen.getByRole('main')).toHaveTextContent('Applicant: Ana Prueba');
    await click('Submit application');
    await step('Application recorded');
    expect(posts()[0]?.headers.Authorization).toBe('Bearer renewed-token');
  });

  it('keeps the draft while the user looks at another page', async () => {
    stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    await userEvent.type(screen.getByLabelText('First name'), 'Ana');
    await userEvent.click(screen.getByRole('link', { name: 'System status' }));
    await userEvent.click(screen.getByRole('link', { name: 'New SNAP application' }));
    expect(await screen.findByLabelText('First name')).toHaveValue('Ana');
  });

  it('erases the draft when the session ends, even if the same user returns', async () => {
    stubApi();
    const { manager } = renderForm();
    await step('Step 1 of 9: People');
    await userEvent.type(screen.getByLabelText('First name'), 'Ana');
    act(() => manager.emitUnloaded());
    expect(screen.getByText(/^Sign in to enter a SNAP application/)).toBeInTheDocument();
    act(() => manager.emitLoaded(fakeUser()));
    expect(await screen.findByLabelText('First name')).toHaveValue('');
  });

  it('warns before leaving only while there is something to lose', async () => {
    stubApi();
    renderForm();
    await step('Step 1 of 9: People');
    expect(unloadBlocked()).toBe(false);
    await userEvent.type(screen.getByLabelText('First name'), 'A');
    expect(unloadBlocked()).toBe(true);
    cleanup();
    expect(unloadBlocked()).toBe(false);
  });
});

describe('removing a person', () => {
  it('asks first, then removes them and asks for a new applicant', async () => {
    stubApi();
    const confirm = vi.fn(() => false);
    vi.stubGlobal('confirm', confirm);
    renderForm();
    await step('Step 1 of 9: People');
    expect(screen.queryByRole('button', { name: 'Remove Person 1' })).not.toBeInTheDocument();
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Add another person');
    await fillPerson(2, { given: 'Luis', born: '2015-03-04' });
    await click('Remove Person 1');
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('Remove Ana Prueba'));
    expect(screen.getAllByLabelText('First name')).toHaveLength(2);
    confirm.mockReturnValue(true);
    await click('Remove Person 1');
    expect(screen.getByLabelText('First name')).toHaveValue('Luis');
    await click('Next');
    await userEvent.click(screen.getByRole('link', { name: /^Who is the applicant/ }));
    await userEvent.selectOptions(screen.getByLabelText('Who is the applicant?'), 'Luis Prueba');
    await click('Next');
    await step('Step 2 of 9: Relationships');
    await click('Back');
    expect(await step('Step 1 of 9: People')).toHaveFocus();
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });
});
