import { act, cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { emptyDraft } from '../intake/draft';
import { toSave } from '../intake/saved';
import { fakeManager } from '../test/fakeAuth';
import {
  AGES,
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

const APPLICANT = ['profile:read', 'own_record:read', 'own_record:link', 'own_application:file'];
const PATH = '/my-records/apply';
const DRAFT = '/v1/me/application-draft';
const KEY = '00000000-0000-4000-8000-000000000777';
const id = (n: number) => `00000000-0000-4000-8000-00000000042${n}`;
const step = (name: string | RegExp) => screen.findByRole('heading', { level: 2, name });
const answer = (question: RegExp, name: string) =>
  userEvent.click(
    within(screen.getByRole('radiogroup', { name: question })).getByRole('radio', { name }),
  );
const FILED = (linked: boolean) =>
  respond(201, {
    filing_id: id(0),
    people: [{ ref: 'p1', person_id: id(9) }],
    applications: [
      { kind: 'magi', application_id: id(1), applicant: id(9), people: [id(9)], waiting: [] },
    ],
    linked,
  });
const ages = () => respond(200, { ages: AGES });

/** An applicant on their own, who asks for Medicaid by the MAGI method, at the review. */
async function toReview() {
  await step('Step 1 of 8: People');
  expect(screen.queryByLabelText('Date of application')).toBeNull(); // dated when received
  expect(screen.getByText(/^Add yourself first/)).toBeInTheDocument();
  await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
  await click('Next');
  await step('Step 2 of 8: Programs');
  await answer(/ask for SNAP/, 'No');
  await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(MAGI\)/));
  for (let i = 0; i < 4; i += 1) await click('Next');
  await nobodyKnows();
  await click('Next');
  await click('Next');
  await step('Step 8 of 8: Review and submit');
}

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('applying online', () => {
  it('asks a signed-out visitor to sign in, and staff to apply their own way', async () => {
    stubApi();
    renderApp(PATH, fakeManager());
    expect(await screen.findByText(/^Sign in to apply for SNAP and Medicaid/)).toBeInTheDocument();
    cleanup();
    stubApi({ permissions: ['profile:read', 'person:write'] });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot apply online/);
  });

  it('files the application signed, and leads to My records once linked', async () => {
    const { posts } = stubApi({
      permissions: APPLICANT,
      post: () => FILED(true),
      get: {
        [DRAFT]: () => respond(404, {}),
        [`/v1/me/intake-ages?on=${emptyDraft().application_date}`]: ages,
      },
    });
    const { container } = renderApp(PATH);
    await toReview();
    expect(
      screen.getByText('Your application is dated the day we receive it.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/^I am signing this application under penalty of perjury/),
    ).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    await click('Sign and submit');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Agree to the statement to sign');
    expect(alert).toHaveTextContent('Type your name to sign');
    expect(posts()).toEqual([]);

    await userEvent.click(screen.getByLabelText('I agree with the statement above'));
    await userEvent.type(screen.getByLabelText('Type your full name to sign'), 'Ana Prueba');
    await click('Sign and submit');
    expect(await step('Application received')).toBeInTheDocument();
    const [sent] = posts();
    expect(sent?.url).toBe('/api/v1/me/applications');
    expect(sent?.body.signature).toEqual({
      name: 'Ana Prueba',
      attested: true,
      attestation: '2026-12-22',
      language: 'en',
    });
    expect(screen.getByText(/^Medicaid.*application number/)).toHaveTextContent(id(1));
    expect(
      screen.getByRole('link', { name: 'Follow your application in My records' }),
    ).toHaveAttribute('href', '/my-records');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says how to follow it when not linked, in the language it was signed in', async () => {
    const { posts } = stubApi({
      permissions: APPLICANT,
      post: () => FILED(false),
      get: { [DRAFT]: () => respond(404, {}) },
    });
    renderApp(PATH);
    await toReview();
    await userEvent.click(screen.getByLabelText('I agree with the statement above'));
    await userEvent.type(screen.getByLabelText('Type your full name to sign'), 'Ana Prueba');
    await act(() => i18n.changeLanguage('es'));
    await click('Firmar y enviar');
    expect(await screen.findByText(/^Para ver su solicitud en línea/)).toBeInTheDocument();
    expect(posts()[0]?.body.signature).toMatchObject({ language: 'es' });
  });

  it('says when this sign-in filed as many as it may today', async () => {
    stubApi({
      permissions: APPLICANT,
      post: () => respond(429, { detail: [{ type: 'too_many_filings', loc: ['body'], msg: 'x' }] }),
      get: { [DRAFT]: () => respond(404, {}) },
    });
    renderApp(PATH);
    await toReview();
    await userEvent.click(screen.getByLabelText('I agree with the statement above'));
    await userEvent.type(screen.getByLabelText('Type your full name to sign'), 'Ana Prueba');
    await click('Sign and submit');
    expect(await screen.findByRole('alert')).toHaveTextContent(/filed as many applications today/);
  });

  it('saves it for this sign-in alone, and refuses a second', async () => {
    let status = 201;
    const { puts } = stubApi({
      permissions: APPLICANT,
      put: () =>
        status === 201
          ? respond(201, { submission_key: KEY, version: 1, saved_at: '2026-12-22T15:00:00Z' })
          : respond(409, { detail: [{ type: 'another_draft', loc: ['path'], msg: 'x' }] }),
      get: { [DRAFT]: () => respond(404, {}) },
    });
    renderApp(PATH);
    await step('Step 1 of 8: People');
    await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
    await click('Save to finish later');
    expect(
      await screen.findByText(/Only you can see it\. Come back to this page/),
    ).toBeInTheDocument();
    const note = screen.getByRole('status');
    expect(within(note).queryByRole('link')).toBeNull();
    const [saved] = puts();
    expect(saved?.url).toMatch(/^\/api\/v1\/me\/application-draft\/[0-9a-f-]{36}$/);
    expect(Object.keys(saved?.body ?? {}).sort()).toEqual(['content', 'version']);
    expect(saved?.body.version).toBe(0);

    status = 409;
    await userEvent.type(group('Person 1').getByLabelText('Last name'), 'z');
    await click('Save to finish later');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /already have another application saved/,
    );
  });

  it('takes up what was saved, or throws it away', async () => {
    const draft = { ...emptyDraft('one'), submission_key: KEY };
    draft.people = draft.people.map((p) => ({ ...p, given_name: 'Ana', family_name: 'Prueba' }));
    const content = toSave(draft, 'people', false, 0).content;
    let saved = true;
    const { posts } = stubApi({
      permissions: APPLICANT,
      post: () => {
        saved = false;
        return respond(204, null);
      },
      get: {
        [DRAFT]: () =>
          saved
            ? respond(200, {
                submission_key: KEY,
                version: 3,
                saved_at: '2026-12-22T15:00:00Z',
                content,
              })
            : respond(404, {}),
      },
    });
    renderApp(PATH);
    expect(
      await screen.findByRole('heading', { name: 'You have an application saved to finish later' }),
    ).toBeInTheDocument();
    await click('Continue it');
    await step('Step 1 of 8: People');
    expect(group('Person 1').getByLabelText('First name')).toHaveValue('Ana');
    cleanup();

    renderApp(PATH);
    await screen.findByRole('button', { name: 'Throw it away and start again' });
    await click('Throw it away and start again');
    expect(posts()[0]?.url).toBe(`/api${DRAFT}/${KEY}/discard`);
    await step('Step 1 of 8: People');
  });

  it('says when it can neither read nor throw away what was saved', async () => {
    stubApi({
      permissions: APPLICANT,
      post: () => respond(500, {}),
      get: {
        [DRAFT]: () =>
          respond(200, {
            submission_key: KEY,
            version: 1,
            saved_at: '2026-12-22T15:00:00Z',
            content: { format: 0 },
          }),
      },
    });
    renderApp(PATH);
    await screen.findByRole('button', { name: 'Continue it' });
    await click('Continue it');
    expect(screen.getByRole('alert')).toHaveTextContent(/can't be opened by this version/);
    await click('Throw it away and start again');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'It could not be thrown away. Try again.',
    );
  });

  it('says when it could not look for what was saved', async () => {
    stubApi({ permissions: APPLICANT, get: { [DRAFT]: () => respond(500, {}) } });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /could not check for an application/,
    );
  });

  it('is offered under My records to those who may apply', async () => {
    stubApi({
      permissions: APPLICANT,
      get: { '/v1/me/people': () => respond(200, { people: [] }) },
    });
    renderApp('/my-records');
    expect(await screen.findByRole('link', { name: 'Apply for SNAP or Medicaid' })).toHaveAttribute(
      'href',
      PATH,
    );
  });
});

const REPRESENTATIVE = 'authorized_representative';

/** Someone who asks for Medicaid and SNAP for Ana, at the step where they add themself. */
async function toRepresentatives() {
  await step(/^Step 1 of \d+: People/);
  await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
  await click('Next');
  await answer(/ask for SNAP/, 'Yes');
  await userEvent.click(group('Ana Prueba asks for').getByLabelText(/\(MAGI\)/));
  // Relationships, living, income, expenses and resources, then the two steps of questions.
  for (let i = 0; i < 9; i += 1) {
    if (screen.queryByRole('heading', { level: 2, name: /Authorized representatives$/ })) return;
    await nobodyKnows();
    await click('Next');
  }
  throw new Error(`Never got there: ${screen.getByRole('main').textContent}`);
}

describe('applying online for someone else', () => {
  const stub = (roles: string[], post: (url: string) => Promise<unknown> = () => FILED(false)) =>
    stubApi({
      permissions: APPLICANT,
      roles,
      post,
      get: { [DRAFT]: () => respond(404, {}) },
    });

  it('has the representative add and sign for themself, each program, accessible throughout', async () => {
    const { posts } = stub([REPRESENTATIVE]);
    const { container } = renderApp(PATH);
    expect(await screen.findByText(/^You are applying for someone who named you/)).toBeVisible();
    expect(screen.getByText(/^Add the person you are applying for first/)).toBeVisible();
    await toRepresentatives();

    // Without them on it, nobody could sign.
    await click('Next');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Add yourself as a representative for Medicaid');
    expect(alert).toHaveTextContent('Add yourself as a representative for SNAP');

    await click('Add a representative');
    const first = group('Representative 1');
    expect(first.getByLabelText('For which program?')).toHaveValue('medicaid');
    await userEvent.type(first.getByLabelText("Representative's name"), 'Rosa Ejemplo');
    await userEvent.selectOptions(
      first.getByLabelText('Why they may act'),
      'Named in a signed designation',
    );
    await userEvent.type(first.getByLabelText('Date signed or shown'), '2026-01-02');
    await userEvent.click(first.getByLabelText('Sign the application'));
    // Who they are is said once.
    await click('Add a representative');
    const second = group('Representative 2');
    expect(second.getByLabelText('For which program?')).toHaveValue('snap');
    expect(second.getByLabelText("Representative's name")).toHaveValue('Rosa Ejemplo');
    await userEvent.click(second.getByLabelText('Apply for the household'));
    expect(await axeViolations(container)).toEqual([]);
    await click('Next');
    await step(/Review and submit$/);

    expect(screen.getByText(/^I may sign this application for the person/)).toBeVisible();
    await userEvent.click(screen.getByLabelText('I agree with the statement above'));
    const name = screen.getByLabelText('Type your full name to sign');
    await userEvent.type(name, 'Ana Prueba');
    await click('Sign and submit');
    expect(screen.getByRole('alert')).toHaveTextContent('Nobody by this name may sign');
    expect(posts()).toEqual([]);

    await userEvent.clear(name);
    await userEvent.type(name, 'rosa  ejemplo');
    await click('Sign and submit');
    await step('Application received');
    expect(posts()[0]?.body.signature).toMatchObject({
      name: 'rosa  ejemplo',
      attestation: '2026-12-29-rep',
    });
    expect(screen.getByText(/ask a worker for a representative's code/)).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('asks someone who may be either whom this one is for, and lets them change it', async () => {
    stub(['applicant', REPRESENTATIVE]);
    renderApp(PATH);
    await step('Who are you applying for?');
    await click('Someone I act for');
    expect(screen.getByText('You are applying for someone you act for.')).toBeVisible();
    await click('Change who I am applying for');
    await click('Myself or my household');
    expect(screen.getByText(/^Add yourself first/)).toBeVisible();
  });
});
