import { act, cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import {
  HOUSEHOLD_REQUESTS,
  PERSON_REQUESTS,
  RECORD_REQUESTS,
  type AnswerWith,
  type RecordAction,
  type RequestName,
  type SnapRecord,
} from '../lib/snapAnswers';
import {
  JOINED,
  RECORDER,
  record,
  RECORDS,
  refuse,
  stubAnswers,
  waitingFor,
} from '../test/answers';
import {
  ANA,
  APPLICATION,
  CHILD_SUPPORT,
  DECISION_ID,
  DEMO,
  LUIS,
  PENDING,
  UNKNOWN,
  uuid,
} from '../test/decisions';
import { fakeManager } from '../test/fakeAuth';
import {
  APPLICATION_ID,
  ASSISTER,
  BEFORE_SIGN_IN,
  button,
  click,
  renderApp,
  respond,
  stubApi,
  WORKER,
} from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/determinations/${DECISION_ID}/answers`;
const APPLICATION_PATH = `/snap/applications/${APPLICATION_ID}/answers`;
const API = `/api/v1/snap/applications/${APPLICATION_ID}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const main = () => screen.getByRole('main');
const loaded = () => screen.findByRole('heading', { level: 2, name: 'On record' });
const form = () => screen.getByRole('form');
const radios = (name: string | RegExp) => within(screen.getByRole('radiogroup', { name }));
const choose = (question: string | RegExp, answer: string) =>
  userEvent.click(radios(question).getByRole('radio', { name: answer }));
const select = (field: string | RegExp, option: string) =>
  userEvent.selectOptions(screen.getByLabelText(field), option);
/** Opens a form for something that no decision asks for. */
const openQuestions = async (request: string, who?: string) => {
  await loaded();
  await select('What is it about?', i18n.t(`record.kinds.${request}`));
  if (who) await select('Who is it about?', who);
  await click('Open the questions');
};
const fact = (
  name: string,
  request: RequestName,
  more: Partial<{ person: string | null; fact_id: string; record_actions: RecordAction[] }> = {},
) => {
  const { person = ANA, fact_id = null, record_actions = [] } = more;
  const answer_with: AnswerWith[] = [{ request, person_id: person, record_id: fact_id }];
  return { fact: name, person, fact_id, record_actions, answer_with, not_recordable_yet: false };
};
function show(path: string, options: Parameters<typeof stubAnswers>[0] = {}) {
  const stubbed = stubAnswers(options);
  const rendered = renderApp(path);
  return { ...stubbed, ...rendered };
}

describe('from a decision to the answer', () => {
  it('leads from each open fact to its question, and then to deciding again', async () => {
    const now = record('ssn', { on_file: true, status: null }, { actions: ['answer'] });
    const { posts, reads, container } = show(`/determinations/${DECISION_ID}`, {
      records: [[], [now]],
    });
    const link = await screen.findByRole('link', { name: /^A Social Security number/ });
    expect(link).toHaveAttribute('href', `${PATH}/needed-2`);
    await userEvent.click(link);

    const heading = await screen.findByRole('heading', {
      name: 'Social Security number: Ana Prueba',
    });
    expect(heading).toHaveFocus();
    expect(form()).toHaveTextContent('A question that stays open is not a “no”');
    expect(form()).not.toHaveTextContent('Is there proof?');
    await choose(/have a Social Security number/, 'Yes');
    const number = screen.getByLabelText('Social Security number');
    expect(number).toHaveAttribute('autocomplete', 'off');
    expect(number).toHaveValue('');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.type(number, '000-12-3456');
    await click('Record');

    const done = await screen.findByText(/^Recorded\. When you have everything/);
    expect(done.closest('[role=status]')).toHaveFocus();
    expect(posts()).toMatchObject([
      {
        url: `${API}/people/${ANA}/ssn`,
        headers: { Authorization: 'Bearer synthetic-access-token' },
        body: { answers: { number: '000123456' }, verified: false, version: null },
      },
    ]);
    expect(await screen.findByText('A number is on file')).toBeInTheDocument();
    expect(document.getElementById('needed-2')).toHaveTextContent(
      'There is an answer on record now. The next decision will show whether more is needed.',
    );
    expect(document.getElementById('needed-1')).not.toHaveTextContent('on record now');
    expect(reads().filter((url) => url === `/api${RECORDS}`)).toHaveLength(2);
    expect(document.body.innerHTML).not.toContain('3456');
    expect(await axeViolations(container)).toEqual([]);
    expect(
      screen.getAllByRole('link', { name: 'Decide this application again' })[0],
    ).toHaveAttribute('href', `/snap/applications/${APPLICATION_ID}`);
  });

  it('goes to the proof of a fact that has to be verified', async () => {
    const bill = record(
      'expenses',
      { type: 'child_support_paid', amount: '150', frequency: 'monthly', for_person_id: null },
      { record_id: CHILD_SUPPORT },
    );
    const proved = { ...bill, verification: 'verified', actions: ['answer', 'contradict'] };
    const { posts } = show(`/determinations/${DECISION_ID}`, {
      determination: PENDING,
      records: [[bill], [proved as SnapRecord]],
    });
    await userEvent.click(await screen.findByRole('link', { name: 'A bill' }));
    await loaded();
    const item = document.getElementById('verify-1') as HTMLElement;
    expect(item).toHaveFocus();
    expect(item).toHaveTextContent('A bill (Child support paid; $150; Every month)');
    expect(main()).toHaveTextContent('Help the household get the proof it needs.');

    await userEvent.click(within(item).getByRole('button', { name: 'There is proof: A bill' }));
    expect(form()).toHaveTextContent('Bill: Child support paid');
    expect(form()).toHaveTextContent('there is proof of everything shown here');
    await click('Record the proof');
    expect(await screen.findByRole('alert')).toHaveFocus();
    await userEvent.click(screen.getByRole('link', { name: /^What is the proof\?/ }));
    const source = screen.getByLabelText('What is the proof?');
    expect(source).toHaveFocus();
    expect(source).toBeInvalid();
    await userEvent.selectOptions(source, 'a document');
    await userEvent.clear(screen.getByLabelText('When did you see it?'));
    await userEvent.type(screen.getByLabelText('When did you see it?'), '2026-11-20');
    await click('Record the proof');
    expect(
      await screen.findByText('This is verified now. The next decision will go by it.'),
    ).toBeVisible();
    expect(posts()).toMatchObject([
      {
        url: `${API}/records/${CHILD_SUPPORT}/verify`,
        body: { version: bill.version, source: 'document', verified_on: '2026-11-20' },
      },
    ]);
    const after = within(document.getElementById('verify-1') as HTMLElement);
    expect(after.queryByRole('button', { name: /^There is proof/ })).not.toBeInTheDocument();
  });

  it('says plainly what cannot be recorded yet, without a link', async () => {
    const use = { ...fact('resource_use', 'resources'), answer_with: [], not_recordable_yet: true };
    stubAnswers({ determination: waitingFor([use]) });
    renderApp(`/determinations/${DECISION_ID}`);
    const text = /What a property, trust or other resource is used for/;
    expect(await screen.findByText(text)).toHaveTextContent('This system cannot record this yet');
    expect(screen.queryByRole('link', { name: text })).not.toBeInTheDocument();
    cleanup();
    renderApp(`${PATH}/needed-1`);
    await loaded();
    const item = document.getElementById('needed-1') as HTMLElement;
    expect(item).toHaveTextContent('This system cannot record this yet');
    expect(within(item).queryByRole('button')).not.toBeInTheDocument();
  });

  it('gives no link to someone who may see decisions but not record answers', async () => {
    stubAnswers({ permissions: WORKER });
    renderApp(`/determinations/${DECISION_ID}`);
    expect(await screen.findByText(/^A Social Security number/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Social Security/ })).not.toBeInTheDocument();
  });

  it('asks what the decision waits for first, and keeps the rest of the record aside', async () => {
    show(`${PATH}/needed-1`, {
      determination: waitingFor([
        {
          ...fact('unfit', 'work-status'),
          answer_with: [
            { request: 'work-status', person_id: ANA, record_id: null },
            { request: 'income', person_id: ANA, record_id: uuid(9) },
          ],
        },
        fact('weekly_work_hours', 'work-status'),
        fact('indian', 'work-status', { person: LUIS }),
      ]),
    });
    await screen.findByRole('form');
    const rest = screen.getByText('Other questions on this record (13)').closest('details');
    expect(rest).not.toHaveAttribute('open');
    expect(rest).not.toContainElement(screen.getByLabelText('Hours of paid work a week'));
    expect(rest).not.toContainElement(
      screen.getByRole('radiogroup', { name: /^Does their physical or mental health/ }),
    );
    expect(rest).toContainElement(screen.getByRole('radiogroup', { name: /Urban Indian/ }));
    await click('Back without recording');
    expect(document.getElementById('needed-1')).toHaveFocus();
    expect(
      button('Or record it under “Income”: Whether they are physically or mentally unfit for work'),
    ).toBeVisible();
  });
});

describe('who is in the household, if another source has different information', () => {
  const pair = { a: ANA, b: LUIS, kind: 'parent' };
  const CASES = [
    ['lives_together', 'lives-together', { together: true }],
    ['eats_together', 'eats-together', { together: true }],
    ['relationship', 'relationships', pair],
  ] as const;
  const WORDS = {
    en: {
      decided: 'How it was decided',
      correct: /^Add or correct answers/,
      lives_together: ['Whether they live in the home', "Living in the applicant's home"],
      eats_together: [
        'Whether they buy and prepare food with the others in the home',
        'Sharing food with the applicant',
      ],
      relationship: [
        'How they are related to the others in the home',
        'How two people are related',
      ],
    },
    es: {
      decided: 'Cómo se decidió',
      correct: /^Agregar o corregir respuestas/,
      lives_together: ['Si vive en la casa', 'Vivir en la casa del solicitante'],
      eats_together: [
        'Si compra y prepara la comida con los demás de la casa',
        'Compartir la comida con el solicitante',
      ],
      relationship: [
        'Qué parentesco tiene con los demás de la casa',
        'Parentesco entre dos personas',
      ],
    },
  };

  it.each(CASES.flatMap((c) => [['en', ...c] as const, ['es', ...c] as const]))(
    'leads from the decision to the form, in %s: %s',
    async (language, name, request, answers) => {
      await i18n.changeLanguage(language);
      const words = WORDS[language];
      const [factName, title] = words[name] as [string, string];
      const doubted = record(request, answers, {
        person_id: name === 'relationship' ? null : LUIS,
        verification: 'discrepant',
        contradicted_by: 'swica',
        contradicted_on: '2026-11-10',
      });
      const open = fact(name, request, {
        person: LUIS,
        fact_id: doubted.record_id,
        record_actions: ['verify', 'contradict'],
      });
      const { container } = show(`/determinations/${DECISION_ID}`, {
        determination: waitingFor([], [open]),
        records: [[doubted]],
      });
      await screen.findByRole('heading', { level: 2, name: words.decided });
      const link = screen.getByRole('link', { name: factName });
      expect(link).toHaveAttribute('href', `${PATH}/verify-1`);
      await userEvent.click(link);
      const item = await waitFor(() => {
        const found = document.getElementById('verify-1');
        expect(found).toHaveFocus();
        return found as HTMLElement;
      });
      await userEvent.click(within(item).getByRole('button', { name: words.correct }));
      expect(within(form()).getByRole('heading')).toHaveTextContent(title);
      expect(within(form()).getAllByRole('radio').length).toBeGreaterThan(0);
      expect(await axeViolations(container)).toEqual([]);
    },
  );
});

describe('living and eating with the applicant, said of the applicant', () => {
  const asked = {
    'lives-together': 'Does the applicant live in this home?',
    'eats-together': 'Does anyone else on the application buy and prepare food with the applicant?',
  };
  const choices = (name: string) =>
    radios(name)
      .getAllByRole('radio')
      .map((radio) => (radio as HTMLInputElement).labels?.[0]?.textContent);
  const openFor = async (title: string) => {
    await loaded();
    await click(`Add or correct answers: ${title}`);
  };

  it('only confirms that the applicant lives in their own home', async () => {
    const now = record('lives-together', { together: true }, { verification: 'discrepant' });
    const { posts, container } = show(APPLICATION_PATH, { latest: null, records: [[now]] });
    await loaded();
    expect(main()).toHaveTextContent(
      'Still needs proof before this is settled: Does the applicant live in this home?.',
    );
    await openFor('Living in their own home');
    expect(choices(asked['lives-together'])).toEqual(['Yes']);
    expect(form()).toHaveTextContent('correct “Home” instead');
    expect(await axeViolations(container)).toEqual([]);
    await choose(asked['lives-together'], 'Yes');
    await choose('Is there proof?', 'Yes');
    await select('What is the proof?', 'a document');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({ answers: { together: true }, verified: true });
  });

  it('asks whether anyone eats with the applicant, if somebody is on record', async () => {
    const now = record('eats-together', { together: true });
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[now]] });
    await loaded();
    expect(main()).toHaveTextContent(`${asked['eats-together']}Yes`);
    await openFor('Sharing food with others on the application');
    expect(choices(asked['eats-together'])).toEqual(['Yes', 'No']);
    expect(form()).not.toHaveTextContent('Nobody is on record');
    await choose(asked['eats-together'], 'No');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `${API}/people/${ANA}/eats-together`,
      body: { answers: { together: false } },
    });
  });

  it.each([
    ['nobody is on record', [], ['No', 'Nobody knows yet']],
    ['the record says no', [record('eats-together', { together: false })], ['No']],
  ])('leads to the other person for a yes, if %s', async (_, records, left) => {
    const { posts, container } = show(APPLICATION_PATH, { latest: null, records: [records] });
    await openQuestions('eats-together', 'Ana Prueba');
    expect(choices(asked['eats-together'])).toEqual(left);
    expect(form()).toHaveTextContent('If someone does, record it for that person:');
    expect(screen.queryByRole('button', { name: 'Record it for Ana Prueba' })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
    await click('Record it for Luis Prueba');
    expect(within(form()).getByRole('heading')).toHaveTextContent(
      'Sharing food with the applicant: Luis Prueba',
    );
    expect(form()).not.toHaveTextContent('Nobody is on record');
    await choose('Does this person buy and prepare food with the applicant?', 'Yes');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `${API}/people/${LUIS}/eats-together`,
      body: { answers: { together: true } },
    });
  });

  it('goes by the records as they are after an answer that changed the other one too', async () => {
    const ana = record('eats-together', { together: true });
    const luis = record('eats-together', { together: true }, { person_id: LUIS });
    const changed = { answers: { together: false } };
    const anaNow = { ...ana, ...changed, version: uuid(7001) };
    const luisNow = { ...luis, ...changed, version: uuid(7002) };
    const { posts, read } = show(APPLICATION_PATH, {
      latest: null,
      records: [
        [ana, luis],
        [anaNow, luisNow],
      ],
      answers: [() => respond(200, { records: [luisNow] })], // only the one that was answered
    });
    await openFor('Sharing food with the applicant');
    await choose('Does this person buy and prepare food with the applicant?', 'No');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    await waitFor(() => expect(read).toHaveBeenCalledTimes(2));

    await waitFor(() => expect(main()).toHaveTextContent(`${asked['eats-together']}No`));
    await openFor('Sharing food with others on the application');
    expect(form()).toHaveTextContent('On record: No.');
    await choose(asked['eats-together'], 'No');
    await choose('Is there proof?', 'Yes');
    await select('What is the proof?', 'a document');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts().map(({ url, body }) => [url, body.version])).toEqual([
      [`${API}/people/${LUIS}/eats-together`, luis.version],
      [`${API}/people/${ANA}/eats-together`, anaNow.version],
    ]);
  });

  it('leads nowhere if the applicant is the only person', async () => {
    const application = { ...APPLICATION, people: APPLICATION.people.slice(0, 1) };
    show(APPLICATION_PATH, { latest: null, application });
    await openQuestions('eats-together');
    expect(choices(asked['eats-together'])).toEqual(['No', 'Nobody knows yet']);
    expect(form()).not.toHaveTextContent('record it for that person:');
  });

  it('keeps both answers and the usual words for everyone else', async () => {
    show(APPLICATION_PATH, { latest: null });
    await openQuestions('lives-together', 'Luis Prueba');
    const usual = "Does this person live in the applicant's home?";
    expect(choices(usual)).toEqual(['Yes', 'No', 'Nobody knows yet']);
  });

  it('names them so when an answer is refused, and in Spanish', async () => {
    await i18n.changeLanguage('es');
    const now = record('lives-together', { together: true });
    const where = ['body', 'answers', 'together'];
    show(APPLICATION_PATH, {
      latest: null,
      records: [[now]],
      answers: [refuse(422, 'answers_conflict', where)],
    });
    await screen.findByRole('heading', { level: 2, name: i18n.t('record.list.title') });
    expect(main()).toHaveTextContent('¿Vive el solicitante en esta casa?Sí');
    await click('Agregar o corregir respuestas: Vivir en su propia casa');
    await choose('¿Vive el solicitante en esta casa?', 'Sí');
    await choose('¿Hay comprobante?', 'Sí');
    await select('¿Cuál es el comprobante?', 'un documento');
    await click('Registrar');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      '¿Vive el solicitante en esta casa?: Estas respuestas',
    );
    expect(choices('¿Vive el solicitante en esta casa?')).toEqual(['Sí']);
  });
});

describe('every form', () => {
  const answered: Partial<Record<RequestName, SnapRecord['answers']>> = {
    income: {
      type: 'self_employment',
      amount: '9',
      frequency: 'hourly',
      hours_per_week: '20',
      business_expenses: '5',
    },
    expenses: { type: 'medical', amount: '40', frequency: 'monthly', for_person_id: LUIS },
    resources: {
      type: 'vehicle',
      value: '900',
      owed: null,
      owners: [{ person_id: ANA, share: '0.3333', can_access: null }],
    },
  };
  const onRecord = RECORD_REQUESTS.map((kind) => record(kind, answered[kind] ?? {}));

  it.each([...PERSON_REQUESTS, ...HOUSEHOLD_REQUESTS])(
    '%s has no answer chosen, and is accessible',
    async (request) => {
      const { container } = show(APPLICATION_PATH, { latest: null });
      await loaded();
      const title = i18n.t(`record.kinds.${request}`);
      await select('What is it about?', title);
      if ((PERSON_REQUESTS as readonly string[]).includes(request))
        await select('Who is it about?', 'Luis Prueba');
      await click('Open the questions');
      expect(form()).toHaveAccessibleName(new RegExp(`^${title}`));
      for (const radio of screen.queryAllByRole('radio')) expect(radio).not.toBeChecked();
      for (const list of screen.queryAllByRole('combobox'))
        if (form().contains(list)) expect(list).toHaveValue('');
      expect(form()).not.toHaveTextContent(/record\.|\{\{/);
      expect(await axeViolations(container)).toEqual([]);
    },
  );

  it.each(onRecord)('$kind says what is on record, and is accessible', async (now) => {
    const { container } = show(APPLICATION_PATH, { latest: null, records: [onRecord] });
    await loaded();
    const name = new RegExp(`^Add or correct answers.*: ${i18n.t(`record.kinds.${now.kind}`)}`);
    await click(name);
    expect(form()).toHaveTextContent('On record: ');
    for (const radio of screen.queryAllByRole('radio')) expect(radio).not.toBeChecked();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('offers "nobody knows" only where it can be recorded', async () => {
    show(APPLICATION_PATH, { latest: null, records: [onRecord] });
    await loaded();
    await click(/^Add or correct answers: Income/);
    const offered = screen.getAllByRole('checkbox').map((box) => box.id);
    expect(offered).toEqual(['business_expenses.unknown']);
    expect(screen.getByLabelText('Type of income')).not.toHaveTextContent('Nobody knows yet');
  });

  it('is in Spanish when Spanish is chosen', async () => {
    await i18n.changeLanguage('es');
    const { container } = show(`${PATH}/needed-3`, {});
    expect(await screen.findByRole('form', { name: 'El hogar en conjunto' })).toHaveTextContent(
      'Nadie lo sabe todavía',
    );
    expect(main()).not.toHaveTextContent(/\b(the|household|record)\b/);
    await click('Registrar');
    expect(screen.getByRole('alert')).toHaveTextContent('no es un “no”');
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('race and ethnicity', () => {
  const TITLE = "The applicant's race and ethnicity";
  const box = (name: string) => within(form()).getByRole('checkbox', { name });

  it('is recorded as the applicant gives it, without asking for proof', async () => {
    const { posts } = show(APPLICATION_PATH, { latest: null });
    await openQuestions('race-ethnicity');
    expect(form()).toHaveTextContent('answering is voluntary');
    expect(form()).toHaveTextContent('will not affect whether the household can get SNAP');
    expect(screen.queryByRole('group', { name: 'Is there proof?' })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(i18n.t('record.about.changed_on'))).not.toBeInTheDocument();
    await select('Is the applicant Hispanic or Latino?', 'Chose not to say');
    await userEvent.click(box('White'));
    await userEvent.click(box('Asian'));
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `${API}/race-ethnicity`,
      body: {
        answers: { ethnicity: 'declined', race: ['asian', 'white'] },
        source: 'self_attested',
        verified: false,
      },
    });
  });

  it('starts a correction from the races on record, and can take them back', async () => {
    const now = record('race-ethnicity', { ethnicity: null, race: ['asian'] });
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[now]] });
    await loaded();
    await click(new RegExp(`^Add or correct answers.*: ${TITLE}`));
    expect(form()).toHaveTextContent('On record: Asian.');
    expect(box('Asian')).toBeChecked();
    // Nothing ticked is not an answer.
    await userEvent.click(box('Asian'));
    await click('Record');
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(posts()).toEqual([]);
    await userEvent.click(box('White'));
    await userEvent.click(box('No answer: leave it open'));
    expect(box('White')).not.toBeChecked();
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      body: { answers: { race: null }, version: now.version },
    });
  });
});

describe('recording', () => {
  it('never sends "nobody knows", and lets an answer be taken back', async () => {
    const { posts } = show(APPLICATION_PATH, { latest: null });
    await openQuestions('household');
    await choose(/farm work/, 'Nobody knows yet');
    await choose(/averaged/, 'No');
    await click(/^Take back this answer: Does the household want bills/);
    expect(radios(/averaged/).getByRole('radio', { name: 'Yes' })).toHaveFocus();
    await choose(/averaged/, 'Yes');
    await choose('Is there proof?', 'Not yet');
    expect(form()).toHaveTextContent('accept any reasonable document');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `${API}/household`,
      body: { answers: { average_expenses: true }, source: 'self_attested', verified: false },
    });
  });

  it('asks whom a foster care or guardianship payment is for, and only for one', async () => {
    const answers = { type: 'wages', amount: '900', frequency: 'monthly', for_person_id: null };
    const { posts } = show(APPLICATION_PATH, {
      latest: null,
      records: [[record('income', answers)]],
    });
    await loaded();
    await click(/^Add or correct answers: Income/);
    expect(screen.queryByLabelText('Whom is the payment for?')).toBeNull();
    await select('Type of income', 'Foster care or guardianship payment');
    await select('Whom is the payment for?', 'Luis Prueba');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body.answers).toMatchObject({ type: 'foster_care', for_person_id: LUIS });
  });

  it('opens from the list of open facts, and asks for proof and a date', async () => {
    const { posts } = show(`${PATH}/needed-3`);
    await screen.findByRole('form');
    await click('Back without recording');
    const item = within(document.getElementById('needed-3') as HTMLElement);
    await userEvent.click(item.getByRole('button', { name: /^Record an answer/ }));
    expect(form()).toHaveAccessibleName('The household as a whole');
    await choose(/farm work/, 'Yes');
    await userEvent.clear(screen.getByLabelText('When did the household say this?'));
    await click('Record');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Is there proof?: Choose or enter an answer.');
    expect(alert).toHaveTextContent('When did the household say this?: Enter a complete date.');
    await choose('Is there proof?', 'Not yet');
    await userEvent.type(screen.getByLabelText('When did the household say this?'), '2026-11-20');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body.reported_on).toBe('2026-11-20');
  });

  it('works with the keyboard alone', async () => {
    const { posts } = show(`${PATH}/needed-3`);
    await screen.findByRole('form');
    const farm = radios(/farm work/).getByRole('radio', { name: 'Yes' });
    for (let i = 0; i < 30 && document.activeElement !== farm; i += 1) await userEvent.tab();
    expect(farm).toHaveFocus();
    await userEvent.keyboard(' ');
    const proof = radios('Is there proof?').getByRole('radio', { name: 'Yes' });
    for (let i = 0; i < 30 && document.activeElement !== proof; i += 1) await userEvent.tab();
    await userEvent.keyboard('{ArrowDown}');
    await userEvent.tab();
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body.answers).toEqual({ farmworker: true });
  });

  it('says that there is nothing to record, and that this is no "no"', async () => {
    const { posts } = show(`${PATH}/needed-3`);
    await screen.findByRole('form');
    await choose(/farm work/, 'Nobody knows yet');
    await click('Record');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveFocus();
    expect(alert).toHaveTextContent('what is open stays open, and it is not a “no”');
    expect(posts()).toEqual([]);
  });

  it('collects typed values, months, lists and dates', async () => {
    const { posts } = show(APPLICATION_PATH, { latest: null });
    await openQuestions('work-status', 'Luis Prueba');
    const hours = screen.getByLabelText('Hours of paid work a week');
    await userEvent.type(hours, '12');
    await userEvent.click(screen.getByLabelText(/^Nobody knows yet: Hours of paid work a week/));
    expect(hours).toHaveValue('');
    await userEvent.click(screen.getByLabelText(/^Nobody knows yet: Hours of paid work a week/));
    await userEvent.type(hours, '15');
    await choose(/three-month time limit/, 'Yes, some months');
    const month = screen.getByLabelText('Add a month');
    const [first, second] = within(month).getAllByRole('option').slice(1);
    await userEvent.selectOptions(month, first as HTMLElement);
    await userEvent.selectOptions(month, second as HTMLElement);
    await click(`Remove ${first?.textContent}`);
    expect(screen.getByLabelText('Add a month')).toHaveFocus();
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    const answers = posts()[0]?.body.answers as Record<string, unknown>;
    expect(answers.weekly_hours).toBe('15');
    expect(answers.countable_months).toEqual([expect.stringMatching(/^\d{4}-\d\d-01$/)]);

    await openQuestions('immigration-history', 'Luis Prueba');
    await choose(/another status before/, 'Yes');
    await userEvent.click(screen.getByLabelText('Refugee'));
    await userEvent.click(screen.getByLabelText('Paroled into the U.S.'));
    await userEvent.click(screen.getByLabelText('Paroled into the U.S.'));
    await choose(/qualified immigration status before/, 'Yes, since a date');
    await userEvent.type(screen.getByLabelText('Since when?'), '2001-02-03');
    await choose(/one of these groups/, 'No, none');
    await choose(/military/, 'No');
    await choose(/August 22, 1996/, 'Yes');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]).toMatchObject({
      url: `${API}/people/${LUIS}/immigration-history`,
      body: {
        answers: {
          earlier_statuses: ['refugee'],
          qualified_since: '2001-02-03',
          groups: [],
          military_connection: false,
          lawfully_residing_on_august_22_1996: true,
        },
      },
    });
  });

  it('leads from five answers that are needed together to the ones somebody knows', async () => {
    show(APPLICATION_PATH, { latest: null });
    await openQuestions('immigration-history', 'Ana Prueba');
    await click('Record only the answers they know');
    expect(form()).toHaveAccessibleName('Citizenship or immigration status: Ana Prueba');
    expect(form()).toHaveTextContent('This record can only hold a yes.');
  });

  it('asks for the address of a home, and for none without one', async () => {
    const { posts } = show(APPLICATION_PATH, { latest: null });
    await openQuestions('home', 'Ana Prueba');
    expect(screen.queryByLabelText('Street address')).not.toBeInTheDocument();
    await select('Where does this person live?', 'In a home');
    expect(form()).not.toHaveTextContent('address on record');
    await userEvent.type(screen.getByLabelText('Street address'), '1 Example St');
    await userEvent.type(screen.getByLabelText('City or town'), 'Testville');
    await userEvent.type(screen.getByLabelText('State (two letters)'), 'ri');
    await userEvent.type(screen.getByLabelText('ZIP code'), '00000');
    await choose('Is there proof?', 'Yes');
    await select('What is the proof?', 'a document');
    await userEvent.type(screen.getByLabelText(/^Since when, if it changed/), '2026-11-10');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({
      answers: {
        living_arrangement: 'private_residence',
        address: { line1: '1 Example St', city: 'Testville', state: 'RI', zip5: '00000' },
      },
      verified: true,
      changed_on: '2026-11-10',
    });
  });

  it.each(['In foster care', 'A boarder, who pays for meals'])(
    'asks if the household wants to include someone: %s',
    async (arrangement) => {
      const { posts, container } = show(APPLICATION_PATH, { latest: null });
      await openQuestions('living-situation', 'Luis Prueba');
      const question = /^Does the household want to include this person/;
      const reminder = /^The household has not been asked yet if it wants to include this person/;
      const how = 'How does this person live with the others in the home?';
      await select(how, 'A roomer, who pays for a room only');
      expect(screen.queryByRole('radiogroup', { name: question })).not.toBeInTheDocument();
      expect(screen.queryByText(reminder)).not.toBeInTheDocument();
      const board = { name: 'Do they pay a reasonable amount for their meals?' };
      expect(screen.queryByRole('radiogroup', board)).not.toBeInTheDocument();
      await select(how, arrangement);
      // Whoever is in foster care is a boarder, whatever is paid.
      const asksBoard = screen.queryByRole('radiogroup', board) !== null;
      expect(asksBoard).toBe(arrangement !== 'In foster care');
      const group = screen.getByRole('radiogroup', { name: question });
      expect(group).toHaveAccessibleDescription(/It is the household's choice.*raise or lower/);
      for (const radio of within(group).getAllByRole('radio')) expect(radio).not.toBeChecked();
      expect(screen.getByText(reminder).closest('[aria-live=polite]')).toBeInTheDocument();
      await choose(question, 'Nobody knows yet');
      expect(screen.getByText(reminder)).toBeInTheDocument();
      expect(await axeViolations(container)).toEqual([]);
      await choose(question, 'No');
      expect(screen.queryByText(reminder)).not.toBeInTheDocument();
      await choose(question, 'Yes');
      await choose('Is there proof?', 'Not yet');
      await click('Record');
      await screen.findByText(/^Recorded\./);
      expect(posts()[0]?.body.answers).toMatchObject({ joins_household: true });
    },
  );

  it('reminds of that question in the list, and leaves it out if nobody answered it', async () => {
    const foster = record('living-situation', { arrangement: 'foster', joins_household: null });
    const { posts } = show(APPLICATION_PATH, {
      latest: null,
      records: [[foster], [{ ...foster, answers: { ...foster.answers, joins_household: true } }]],
    });
    await loaded();
    expect(main()).toHaveTextContent('Please ask before deciding');
    await click(/^Add or correct answers: How they live/);
    await choose(/want to include this person/, 'Nobody knows yet');
    await select('In what kind of place do they live?', 'In a home');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body.answers).toEqual({ place: 'home' });
    await waitFor(() => expect(main()).not.toHaveTextContent('Please ask before deciding'));
  });

  it.each([false, true])('does not remind of it once the household said %s', async (answer) => {
    const answers = { arrangement: 'boarder', joins_household: answer };
    show(APPLICATION_PATH, { latest: null, records: [[record('living-situation', answers)]] });
    await loaded();
    expect(main()).toHaveTextContent('A boarder, who pays for meals');
    expect(main()).not.toHaveTextContent('Please ask before deciding');
  });

  it('takes back what the household wants, and forgets it with the arrangement', async () => {
    const foster = { arrangement: 'foster', joins_household: false, pays_reasonable_board: null };
    const { posts } = show(APPLICATION_PATH, {
      latest: null,
      records: [[record('living-situation', foster)]],
    });
    await loaded();
    await click(/^Add or correct answers: How they live/);
    await choose(/want to include this person/, 'Nobody knows yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body.answers).toEqual({ joins_household: null });
    await click(/^Add or correct answers: How they live/);
    const how = 'How does this person live with the others in the home?';
    await select(how, 'A roomer, who pays for a room only');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]?.body.answers).toEqual({ arrangement: 'roomer', joins_household: null });
  });

  it('says when a change is only for a later decision', async () => {
    const later = record('household', { farmworker: true }, { counts: false });
    show(`${PATH}/needed-3`, { answers: [() => respond(200, { records: [later] })] });
    await screen.findByRole('form');
    await choose(/farm work/, 'Yes');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    expect(await screen.findByText(/^Recorded, for a later decision\./)).toBeInTheDocument();
  });

  it('records why there is no Social Security number', async () => {
    const { posts, container } = show(`${PATH}/needed-2`);
    await screen.findByRole('form');
    await choose(/have a Social Security number/, 'No');
    await select('Why is there no number?', 'Applied for one');
    await choose('Is there proof?', 'Yes');
    await select('What is the proof?', 'a document');
    expect(await axeViolations(container)).toEqual([]);
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({ answers: { status: 'applied' }, verified: true });
  });
});

describe('what is verified already', () => {
  const openRecord = async (now: SnapRecord, title: string) => {
    const shown = show(APPLICATION_PATH, { latest: null, records: [[now]] });
    await loaded();
    await click(`Add or correct answers: ${title}`);
    return shown;
  };

  it('warns before a verified record would have to be proved again', async () => {
    const pay = record(
      'income',
      { type: 'wages', amount: '500', frequency: 'weekly', hours_per_week: null },
      { verification: 'verified', source: 'document' },
    );
    await openRecord(pay, 'Income: Wages or salary');
    expect(screen.queryByText(/it has to be proved again/)).not.toBeInTheDocument();
    await choose('Is there proof?', 'Not yet');
    expect(
      screen.getByText(/it has to be proved again/).closest('[aria-live=polite]'),
    ).toBeInTheDocument();
  });

  it('says that what is proved stays so when something is added', async () => {
    const work = record(
      'work-status',
      { unfit: true, pregnant: true },
      { verification: 'verified', source: 'document', without_proof: ['pregnant'] },
    );
    await openRecord(work, 'Work and what can excuse from the work rules');
    await choose('Is there proof?', 'Not yet');
    expect(form()).toHaveTextContent('What the household has proved already stays proved.');
    await click('Back without recording');
    expect(button(/^Add or correct answers/)).toHaveFocus();
    expect(main()).toHaveTextContent(
      "Taken on the household's word, no proof needed: Are they pregnant?.",
    );
  });

  describe('when an answer needs proof beside others that are proved', () => {
    const work = record(
      'work-status',
      { unfit: true, weekly_hours: null },
      { verification: 'verified', source: 'document' },
    );
    async function refused() {
      const stubbed = show(APPLICATION_PATH, {
        latest: null,
        records: [[work]],
        answers: [
          refuse(409, 'proof_on_record', ['body', 'answers', 'weekly_hours']),
          () => respond(200, { records: [] }),
        ],
      });
      await loaded();
      await click(/^Add or correct answers: Work/);
      await userEvent.type(screen.getByLabelText('Hours of paid work a week'), '25');
      await choose('Is there proof?', 'Not yet');
      await click('Record');
      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent('The proof the household already gave is safe');
      expect(screen.getByLabelText('Hours of paid work a week')).toHaveValue('25');
      return { ...stubbed, alert };
    }

    it('offers to keep the proof and decide, first of all', async () => {
      const { alert, container, posts } = await refused();
      expect(await axeViolations(container)).toEqual([]);
      expect(alert).toHaveTextContent('If that is not enough, it asks for this answer');
      expect(alert).toHaveTextContent('even if what is proved already would have been enough');
      const list = within(alert).getByRole('heading', { name: 'What would you like to do?' })
        .nextElementSibling as HTMLElement;
      const ways = within(list).getAllByRole('listitem');
      expect(ways).toHaveLength(3);
      const decide = within(ways[0] as HTMLElement).getByRole('link', {
        name: 'Keep the proof and decide now',
      });
      expect(decide).toHaveAttribute('href', `/snap/applications/${APPLICATION_ID}`);
      expect(posts()).toHaveLength(1);
      expect(posts()[0]?.body).not.toHaveProperty('wait_for_proof');
    });

    it('can send it with its proof', async () => {
      const { posts } = await refused();
      await click('There is proof of it: add that');
      expect(screen.getByLabelText('What is the proof?')).toHaveFocus();
      expect(screen.queryByRole('button', { name: /add that/ })).not.toBeInTheDocument();
      await select('What is the proof?', 'a document');
      await click('Record');
      await screen.findByText(/^Recorded\./);
      expect(posts()[1]?.body).toMatchObject({
        answers: { weekly_hours: '25' },
        source: 'document',
        verified: true,
        version: work.version,
      });
      expect(posts()[1]?.body).not.toHaveProperty('wait_for_proof');
    });

    it('has decisions wait for its proof only when the worker chooses that', async () => {
      const { posts } = await refused();
      await click('Record it now and wait for its proof');
      await screen.findByText(/^Recorded\./);
      expect(posts()[1]?.body).toMatchObject({
        answers: { weekly_hours: '25' },
        verified: false,
        wait_for_proof: true,
      });
    });
  });

  it('shows what is proved already, and takes back a report that waits', async () => {
    const waits = record(
      'work-status',
      { unfit: true, weekly_hours: '25', pregnant: null },
      { proved: ['unfit'] },
    );
    const about = (name: string) => fact(name, 'work-status', { fact_id: waits.record_id });
    const { posts, container } = show(PATH, {
      records: [[waits]],
      determination: waitingFor([], [about('unfit'), about('weekly_work_hours')]),
    });
    await loaded();
    const [proved, waiting] = ['verify-1', 'verify-2'].map(
      (id) => document.getElementById(id) as HTMLElement,
    ) as [HTMLElement, HTMLElement];
    expect(proved).toHaveTextContent('This is proved already, so do not ask for that proof again.');
    const takeBack = { name: 'Take back the answer: Hours of paid work a week' };
    // The decision may wait for what is proved, because of the answer beside it.
    expect(within(proved).getByRole('button', takeBack)).toBeInTheDocument();
    expect(waiting).not.toHaveTextContent('This is proved already');
    expect(waiting).toHaveTextContent('“Hours of paid work a week” still waits for proof.');
    expect(main()).toHaveTextContent(
      'Proved already, so do not ask the household for this proof again: Does their physical',
    );
    expect(main()).toHaveTextContent('Not proved yet: Hours of paid work a week. Some answers');

    await userEvent.click(within(proved).getByRole('button', takeBack));
    expect(form()).toHaveTextContent('the proof the household already gave counts again');
    const takenBack = screen.getByLabelText(/^Nobody knows yet: Hours of paid work a week/);
    expect(takenBack).toBeChecked();
    expect(takenBack.closest('details')).toBeNull(); // not among the other questions
    expect(form()).not.toHaveTextContent('Is there proof?');
    expect(await axeViolations(container)).toEqual([]);
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({
      answers: { weekly_hours: null },
      verified: false,
      version: waits.version,
    });
  });

  it('settles a contradiction answer by answer, without asking for proof twice', async () => {
    const doubted = record(
      'work-status',
      { unfit: true, weekly_hours: '25', program_hours: '3' },
      { verification: 'discrepant', contradicted_by: 'swica', proved: ['unfit'] },
    );
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[doubted]] });
    await loaded();
    expect(main()).toHaveTextContent(
      'Still needs proof before this is settled: Hours of paid work a week; Hours a week in a work program.',
    );
    await click(/^Add or correct answers: Work/);
    expect(form()).toHaveTextContent('The answers can be proved one after the other');
    await userEvent.type(screen.getByLabelText('Hours of paid work a week'), '20');
    await choose('Is there proof?', 'Yes, and of everything else here that is not proved yet');
    await select('What is the proof?', 'a document');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body.answers).toEqual({ weekly_hours: '20', program_hours: '3' });
  });

  it('settles a contradicted stay, which no request answers', async () => {
    const stay = record(
      'stay',
      {},
      { verification: 'discrepant', contradicted_by: 'document', actions: ['verify', 'rule-out'] },
    );
    const open = {
      ...fact('living_arrangement', 'home', { fact_id: stay.record_id }),
      answer_with: [],
      record_actions: ['verify', 'rule-out'] as RecordAction[],
    };
    show(`${PATH}/verify-1`, { records: [[stay]], determination: waitingFor([], [open]) });
    await loaded();
    const item = within(document.getElementById('verify-1') as HTMLElement);
    expect(item.getAllByRole('button').map((b) => b.textContent?.split(':')[0])).toEqual([
      'There is proof',
      'It is not so after all',
    ]);
    expect(item.queryByText(/cannot record this yet/)).not.toBeInTheDocument();
  });

  it('offers proof of everything on a record that is not verified', async () => {
    const work = record('work-status', { unfit: true });
    const { posts } = await openRecord(work, 'Work and what can excuse from the work rules');
    await choose(/Are they pregnant/, 'Yes');
    await choose('Is there proof?', 'Not yet');
    expect(form()).not.toHaveTextContent(/stays proved|proved again/);
    await choose('Is there proof?', 'Yes, and of everything else here that is not proved yet');
    await select('What is the proof?', 'a worker, who checked it');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({
      answers: { pregnant: true, unfit: true },
      source: 'caseworker',
      verified: true,
      version: work.version,
    });
  });
});

describe('what can go against the household', () => {
  const bars = ['intentional_program_violation'];

  it('says that a match stops nobody until it is verified', async () => {
    const { posts, container } = show(`${PATH}/needed-1`);
    await screen.findByRole('form');
    expect(
      radios(/check of the records/).getByRole('radio', { name: 'Nobody knows yet' }),
    ).toBeVisible();
    await choose(/check of the records/, 'Something was found');
    await userEvent.click(screen.getByLabelText(/intentional program violation/));
    expect(form()).toHaveTextContent(
      'It stops nobody from getting SNAP until it is verified, and the household gets the chance to contest it (7 CFR 273.2(f)(11)(ii)).',
    );
    await select('Where was this checked?', 'a worker, who checked it');
    expect(await axeViolations(container)).toEqual([]);
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({
      answers: { disqualifications: bars },
      source: 'caseworker',
      verified: false,
    });
  });

  it('starts from the matches on record, and warns when the record is verified', async () => {
    const match = record(
      'disqualifications',
      { disqualifications: bars },
      { verification: 'verified', source: 'caseworker' },
    );
    show(APPLICATION_PATH, { latest: null, records: [[match]] });
    await loaded();
    expect(main()).not.toHaveTextContent('This is only a lead.');
    await click(/^Add or correct answers: Check of the SNAP/);
    await choose(/check of the records/, 'Something was found');
    expect(screen.getByLabelText(/intentional program violation/)).toBeChecked();
    await userEvent.click(screen.getByLabelText(/^Fleeing a felony/));
    expect(form()).toHaveTextContent('This record is verified already, so what you add counts');
  });

  it('reminds of the chance to contest before a match is verified', async () => {
    const match = record(
      'disqualifications',
      { disqualifications: bars },
      { verification: 'pending', source: 'caseworker' },
    );
    show(APPLICATION_PATH, { latest: null, records: [[match]] });
    await loaded();
    expect(main()).toHaveTextContent('This is only a lead.');
    expect(main()).not.toHaveTextContent('Not proved yet');
    await click(/^There is proof: Check of the SNAP/);
    expect(form()).toHaveTextContent(/give the household the chance to contest it/);
  });

  it('records a contradiction with a chance to explain, and settles it', async () => {
    const now = record(
      'income',
      { type: 'wages', amount: '500', frequency: 'weekly', hours_per_week: null },
      { actions: ['answer', 'verify', 'contradict'] },
    );
    const doubted: SnapRecord = {
      ...now,
      version: uuid(7001),
      verification: 'discrepant',
      contradicted_by: 'work_number',
      contradicted_on: '2026-11-20',
    };
    const undated = { ...doubted, contradicted_on: null };
    const { posts, container } = show(APPLICATION_PATH, {
      latest: null,
      records: [[now], [doubted], [undated]],
    });
    await loaded();
    await click('Another source says otherwise: Income: Wages or salary');
    expect(form()).toHaveTextContent(
      'Give the household a chance to explain before anything is decided on it (7 CFR 273.2(f)(4)(iv)).',
    );
    expect(await axeViolations(container)).toEqual([]);
    await select('Which source has different information?', 'The Work Number (employers)');
    await click('Record that it has to be settled');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `${API}/records/${now.record_id}/contradict`,
      body: { version: now.version, contradicted_by: 'work_number' },
    });
    expect(
      await screen.findByText(
        'Another source has different information: The Work Number (employers), November 20, 2026.',
      ),
    ).toBeInTheDocument();
    expect(main()).not.toHaveTextContent(/discrepan|failed|contradict/i);
    expect(main()).toHaveTextContent('Still needs proof before this is settled: Type of income;');

    await click(/^Add or correct answers: Income/);
    expect(form()).toHaveTextContent('Give the household a chance to explain first.');
    await userEvent.type(screen.getByLabelText('Amount each time, before taxes'), '450');
    await choose('Is there proof?', 'Yes, and of everything else here that is not proved yet');
    await select('What is the proof?', 'a document');
    await click('Record');
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(posts()[1]?.body).toMatchObject({
      answers: { type: 'wages', amount: '450', frequency: 'weekly' },
      verified: true,
      version: doubted.version,
    });
    expect(
      await screen.findByText(
        'Another source has different information: The Work Number (employers).',
      ),
    ).toBeInTheDocument();
  });

  it('takes a record off only with proof, and asks for the household first', async () => {
    const stay = record(
      'stay',
      {},
      { valid_from: '2026-10-01', valid_to: '2026-12-01', actions: ['verify', 'rule-out'] },
    );
    const other = record('stay', {}, { valid_from: '2026-11-02', actions: ['rule-out'] });
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[stay, other]] });
    await loaded();
    expect(main()).toHaveTextContent('A stay since November 2, 2026');
    await click('It is not so after all: A stay from October 1, 2026 to December 1, 2026');
    expect(form()).toHaveTextContent('ask the household first');
    await select('What shows that it is not so?', 'someone who knows the household');
    await click('Take it off the record');
    await waitFor(() => expect(posts()[0]?.url).toBe(`${API}/records/${stay.record_id}/rule-out`));
  });

  it('shows a status the household chose not to give, which can only be taken off', async () => {
    const declined = record('status-declined', { declined: true }, { actions: ['rule-out'] });
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[declined]] });
    await loaded();
    expect(main()).toHaveTextContent('Status not given');
    for (const name of [/^There is proof/, /^Another source says otherwise/, /^Add or correct/])
      expect(screen.queryByRole('button', { name })).toBeNull();
    await click(/^It is not so after all/);
    await select('What shows that it is not so?', 'someone who knows the household');
    await click('Take it off the record');
    await waitFor(() =>
      expect(posts()[0]?.url).toBe(`${API}/records/${declined.record_id}/rule-out`),
    );
  });

  it('records that USCIS is checking a status, which delays nobody', async () => {
    const status = { status: 'refugee', granted_on: null };
    const now = record('immigration-status', status, { actions: ['uscis-check'] });
    const checking = { ...now, verification: 'pending', actions: [] };
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[now], [checking]] });
    await loaded();
    await click(/^USCIS is checking it/);
    expect(form()).toHaveTextContent('nobody is delayed or turned down over this status');
    await userEvent.clear(screen.getByLabelText('When was the form sent?'));
    await click('Record the check');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'When was the form sent?: Enter a complete date.',
    );
    await userEvent.type(screen.getByLabelText('When was the form sent?'), '2026-11-21');
    await click('Record the check');
    expect(await screen.findByText(/^USCIS is checking this status\. Meanwhile/)).toBeVisible();
    expect(posts()[0]?.body).toEqual({ version: now.version, sent_on: '2026-11-21' });
  });
});

describe('what is on record', () => {
  it('shows each record by person, in words, and never names a kind of place', async () => {
    const car = record(
      'resources',
      {
        type: 'vehicle',
        value: '900',
        owed: '0',
        owners: [
          { person_id: ANA, share: '0.5', can_access: true },
          { person_id: LUIS, share: '0.5', can_access: false },
        ],
      },
      { person_id: null, actions: ['answer'] },
    );
    const none = { actions: [] };
    const { container } = show(APPLICATION_PATH, {
      latest: null,
      records: [
        [
          record('home', { living_arrangement: 'group_home', address: null }),
          record('home', {
            living_arrangement: 'private_residence',
            address: {
              line1: '1 Example St',
              line2: null,
              city: 'Testville',
              state: 'RI',
              zip5: '00000',
            },
          }),
          record('ssn', { on_file: false, status: 'good_cause' }),
          record('disability-finding', { determined_by: 'ssa' }, none),
          record('job', { hours_per_week: '20' }, none),
          record('job', { hours_per_week: null }, none),
          record('pregnancy', {}, { ...none, reported_on: null, source: 'synthetic' }),
          record('immigration-history', {
            earlier_statuses: ['refugee'],
            qualified_since: '2001-02-03',
            groups: [],
            military_connection: false,
            lawfully_residing_on_august_22_1996: true,
          }),
          record('immigration-history', { qualified_since: 'none' }),
          record('work-status', { countable_months: ['2026-01-01'], extension_months: [] }),
          record('immigration-status', { qualifying_quarters: 40 }),
          record('relationships', { a: ANA, b: LUIS, kind: 'parent' }),
          car,
          record(
            'resource-ownership',
            { resource_id: car.record_id, share: '0.5', can_access: null },
            { person_id: LUIS, actions: ['contradict'] },
          ),
          record(
            'resource-ownership',
            { resource_id: uuid(8999), share: '1', can_access: true },
            { person_id: LUIS, actions: [], proved: ['share'] },
          ),
        ],
      ],
    });
    await loaded();
    for (const text of [
      'Another answer, not named here',
      '1 Example St, Testville, RI, 00000',
      'Has a good reason for not having applied',
      'Found bySocial Security Administration',
      'Paid hours a week20',
      'Proof: not verified. From: another source.',
      'Proof: not verified. From: the household, November 4, 2026.',
      'February 3, 2001',
      'No, there was none',
      'January 2026',
      'Ana Prueba: 50%, can use it; Luis Prueba: 50%, cannot get at it',
      'nobody has asked if they can get at it',
      'this proof again: Their share.',
    ])
      expect(main()).toHaveTextContent(text);
    expect(container).not.toHaveTextContent(/group.home/i);
    expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
      'Ana Prueba',
      'Luis Prueba',
      'The household',
    ]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('corrects the share of a resource with all its owners', async () => {
    const owners = [{ person_id: ANA, share: '1', can_access: true }];
    const savings = record(
      'resources',
      { type: 'savings', value: '900', owed: '0', owners },
      { person_id: null, actions: ['answer'] },
    );
    const { posts, container } = show(APPLICATION_PATH, {
      latest: null,
      records: [[savings]],
    });
    await loaded();
    await click(/^Add or correct answers, or add proof: Resource/);
    expect(screen.getByLabelText('Ana Prueba owns all or part of it')).toBeChecked();
    await userEvent.click(screen.getByLabelText('Luis Prueba owns all or part of it'));
    await userEvent.type(screen.getByLabelText(/^How much of it belongs to Ana/), '50');
    await userEvent.type(screen.getByLabelText(/^How much of it belongs to Luis/), '50');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    expect(screen.getByRole('alert')).toHaveTextContent('Who owns it?: Choose or enter an answer.');
    expect(await axeViolations(container)).toEqual([]);
    expect(form()).not.toHaveTextContent('cannot get at their share');
    await choose(/^Can Luis/, 'No');
    await choose('Is there proof?', 'Yes');
    expect(form()).not.toHaveTextContent('cannot get at their share');
    await choose('Is there proof?', 'Not yet');
    expect(form()).toHaveTextContent('If someone cannot get at their share, that needs proof too.');
    await choose(/^Can Luis/, 'Yes');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]).toMatchObject({
      url: `${API}/resources/${savings.record_id}`,
      body: {
        answers: {
          owners: [
            { person_id: ANA, share: '0.5', can_access: true },
            { person_id: LUIS, share: '0.5', can_access: true },
          ],
        },
        version: savings.version,
      },
    });
  });

  it('finds the record about two people, whichever is named first', async () => {
    const now = record('relationships', { a: ANA, b: LUIS, kind: 'parent' }, { person_id: null });
    const { posts } = show(APPLICATION_PATH, { latest: null, records: [[now]] });
    await loaded();
    await select('What is it about?', 'How two people are related');
    await click('Open the questions');
    await select('First person', 'Luis Prueba');
    await select('Second person', 'Ana Prueba');
    expect(form()).toHaveTextContent('On record: The first is a parent of the second.');
    await select('How are they related?', 'None of these');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body).toMatchObject({
      answers: { a: LUIS, b: ANA, kind: 'none' },
      version: now.version,
    });
    await click(/^Add or correct answers: How two people/);
    expect(screen.getByLabelText('First person')).toHaveValue(ANA);
  });
});

describe('when it is refused', () => {
  const farm = async (answer = 'Yes') => {
    await screen.findByRole('form');
    await choose(/farm work/, answer);
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    return screen.findByRole('alert');
  };

  it('reloads a record that someone else changed, and keeps what was typed', async () => {
    const now = record('household', { farmworker: true }, { person_id: null });
    const newer = { ...now, version: uuid(7002), answers: { farmworker: true, destitute: true } };
    const { posts, container } = show(`${PATH}/needed-3`, {
      records: [[now], [newer]],
      answers: [
        refuse(409, 'record_changed', ['body', 'version']),
        () => respond(200, { records: [] }),
      ],
    });
    const alert = await farm('No');
    expect(alert).toHaveFocus();
    expect(alert).toHaveTextContent('Someone else changed this record in the meantime.');
    expect(within(alert).queryByRole('link')).not.toBeInTheDocument();
    expect(radios(/farm work/).getByRole('radio', { name: 'No' })).toBeChecked();
    await userEvent.click(screen.getByText(/^Other questions on this record/));
    expect(screen.getByRole('radiogroup', { name: /without money/ })).toHaveAccessibleDescription(
      'On record: Yes.',
    );
    expect(await axeViolations(container)).toEqual([]);
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts().map((p) => p.body.version)).toEqual([now.version, newer.version]);
    expect(posts()[1]?.body.answers).toEqual({ farmworker: false });
  });

  it('leads to the field that the API names, also among the other questions', async () => {
    show(`${PATH}/needed-3`, {
      answers: [refuse(422, 'answers_conflict', ['body', 'answers', 'destitute'])],
    });
    const alert = await farm();
    expect(alert).toHaveTextContent('Nothing was recorded yet. What you entered is still here.');
    await userEvent.click(
      within(alert).getByRole('link', { name: /^If so, .*These answers do not fit together/ }),
    );
    const field = screen.getByRole('radiogroup', { name: /without money/ });
    expect(field.closest('details')).toHaveAttribute('open');
    expect(within(field).getByRole('radio', { name: 'Yes' })).toHaveFocus();
    expect(field).toBeInvalid();
    expect(field).toHaveAccessibleDescription(/These answers do not fit together/);
  });

  it.each<[string, (string | number)[]]>([
    ['an unknown place', ['body', 'answers', 'something', 3, 'else']],
    ['the address of the request', ['path', 'application_id']],
    ['the body as a whole', ['body', 'answers']],
  ])('never loses an error about %s', async (_, loc) => {
    show(`${PATH}/needed-3`, { answers: [refuse(422, 'a_later_type', loc)] });
    const alert = await farm();
    expect(alert).toHaveTextContent('The system did not accept this. English from the API');
    expect(within(alert).getByText('English from the API')).toHaveAttribute('lang', 'en');
    expect(within(alert).queryByRole('link')).not.toBeInTheDocument();
  });

  it('ties an error to one owner, or to all of them', async () => {
    const owners = [{ person_id: LUIS, share: '1', can_access: true }];
    const savings = record('resources', { type: 'savings', value: '1', owed: '0', owners });
    const at = (...loc: (string | number)[]) =>
      refuse(422, 'share_range', ['body', 'answers', 'owners', ...loc]);
    show(APPLICATION_PATH, {
      latest: null,
      records: [[savings]],
      answers: [at(0, 'share'), at(0), at(0, 'share'), at()],
    });
    await loaded();
    await click(/^Add or correct answers, or add proof: Resource/);
    await userEvent.type(screen.getByLabelText(/^How much of it belongs to Luis/), '50');
    await choose('Is there proof?', 'Not yet');
    // An error about all of them leads to the first one that was sent.
    const [share, owner] = [`owners.${LUIS}.share`, `owners.${LUIS}`];
    for (const id of [share, owner, share, owner]) {
      await click('Record');
      await waitFor(() =>
        expect(
          screen.getByRole('link', { name: /^Who owns it\?: Enter a percentage/ }),
        ).toHaveAttribute('href', `#${id}`),
      );
    }
  });

  it.each([
    [401, 'Your sign-in expired, so nothing was recorded.'],
    [403, 'Your account is not allowed to record this.'],
    [404, 'This is not part of this application anymore.'],
  ])('explains a %i', async (status, message) => {
    const { reads } = show(`${PATH}/needed-3`, {
      answers: [() => respond(status, { detail: 'in words' })],
    });
    expect(await farm()).toHaveTextContent(message);
    expect(reads().filter((url) => url === `/api${RECORDS}`)).toHaveLength(1);
  });

  it('does not claim that nothing was recorded when the connection fails', async () => {
    const { reads } = show(`${PATH}/needed-3`, {
      records: [[], null, []],
      answers: [() => Promise.reject(new TypeError('network down'))],
    });
    await screen.findByRole('form');
    await choose(/farm work/, 'Yes');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    expect(await screen.findByText(/^We could not confirm that this was recorded/)).toBeVisible();
    expect(reads().filter((url) => url === `/api${RECORDS}`)).toHaveLength(2);
    // The page keeps what it has, and says that it may be old.
    expect(screen.getByText(/could not be loaded again/)).toBeVisible();
    expect(radios(/farm work/).getByRole('radio', { name: 'Yes' })).toBeChecked();
    await click('Load again');
    await waitFor(() =>
      expect(screen.queryByText(/could not be loaded again/)).not.toBeInTheDocument(),
    );
  });

  it('empties the Social Security number as soon as it is sent, and asks for it again', async () => {
    show(`${PATH}/needed-2`, {
      answers: [refuse(409, 'ssn_in_use', ['body', 'answers', 'number'])],
    });
    await screen.findByRole('form');
    await choose(/have a Social Security number/, 'Yes');
    await userEvent.type(screen.getByLabelText('Social Security number'), '12');
    await click('Record');
    expect(screen.getByRole('alert')).toHaveTextContent('Enter all nine digits.');
    const number = screen.getByLabelText('Social Security number');
    expect(number).toHaveValue('12');
    await userEvent.type(number, '3456789');
    await click('Record');
    expect(await screen.findByText(/^The number is not kept on this page/)).toBeVisible();
    expect(number).toHaveValue('');
    expect(number).toHaveAccessibleDescription(/is on record for someone else/);
  });

  it('says when too many numbers were given lately, under the number', async () => {
    show(`${PATH}/needed-2`, {
      answers: [refuse(429, 'too_many_numbers', ['body', 'answers', 'number'])],
    });
    await screen.findByRole('form');
    await choose(/have a Social Security number/, 'Yes');
    const number = screen.getByLabelText('Social Security number');
    await userEvent.type(number, '123456789');
    await click('Record');
    expect(await screen.findByText(/^The number is not kept on this page/)).toBeVisible();
    expect(number).toHaveAccessibleDescription(/many Social Security numbers lately/);
  });

  it('sends once, however often the button is pressed, and stays where the user goes', async () => {
    let answer: (value: unknown) => void = () => undefined;
    const { posts, reads } = show(`${PATH}/needed-3`, {
      answers: [() => new Promise((resolve) => (answer = resolve))],
    });
    await screen.findByRole('form');
    await choose(/farm work/, 'Yes');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await click('Record');
    expect(screen.getByText('Recording…')).toHaveAttribute('role', 'status');
    expect(posts()).toHaveLength(1);
    await userEvent.click(screen.getByRole('link', { name: 'System status' }));
    await act(async () => answer(await respond(200, { records: [] })));
    expect(screen.getByRole('heading', { level: 1, name: 'System status' })).toBeVisible();
    // Each read is a disclosure, so nothing is read again for a page that is gone.
    expect(reads().filter((url) => url === `/api${RECORDS}`)).toHaveLength(1);
  });

  it('says so when a record is gone by the time it is proved', async () => {
    const now = record('income', { type: 'wages', amount: '5', frequency: 'weekly' });
    const { posts } = show(APPLICATION_PATH, {
      latest: null,
      records: [[now], []],
      answers: [refuse(409, 'not_for_this_record', ['path', 'record_id'])],
    });
    await loaded();
    await click(/^There is proof: Income/);
    await select('What is the proof?', 'a document');
    await click('Record the proof');
    expect(await screen.findByRole('alert')).toHaveTextContent('This can no longer be done');
    await click('Record the proof');
    expect(screen.getByRole('alert')).toHaveTextContent('This is no longer on record.');
    expect(posts()).toHaveLength(1);
  });
});

describe('the page', () => {
  it('shows what the latest decision waits for, with its DEMO MODE label', async () => {
    const { reads } = show(APPLICATION_PATH, {
      determination: { ...DEMO, facts_needed: UNKNOWN.facts_needed },
    });
    await loaded();
    expect(screen.getByText(/^For the decision of December 13, 2026/)).toHaveTextContent(
      /DEMO MODE For the decision of .*: Eligible\. See the decision$/,
    );
    expect(reads()).toEqual([
      API,
      `/api${RECORDS}`,
      `/api${JOINED}`,
      `/api/v1/determinations/${DECISION_ID}`,
    ]);
  });

  it('says when nothing is decided yet, or when nothing is open', async () => {
    show(APPLICATION_PATH, { latest: null });
    await loaded();
    expect(main()).toHaveTextContent('No decision has been made yet.');
    expect(screen.getByRole('link', { name: 'Decide this application' })).toBeVisible();
    cleanup();
    show(PATH, { determination: waitingFor([]) });
    await loaded();
    expect(main()).toHaveTextContent('This decision waits for nothing.');
  });

  it('points to a newer decision', async () => {
    show(PATH, { latest: uuid(117) });
    await loaded();
    expect(screen.getByRole('link', { name: 'See what it still needs' })).toHaveAttribute(
      'href',
      APPLICATION_PATH,
    );
  });

  it('tells a record that is gone from one that is still open', async () => {
    const still = record('income', { type: 'wages', amount: '5', frequency: 'weekly' });
    show(PATH, {
      records: [[still]],
      determination: waitingFor(
        [],
        [
          fact('income', 'income', { fact_id: still.record_id }),
          fact('disability_finding', 'disability-benefits', { fact_id: uuid(8998) }),
          fact('lives_together', 'lives-together'),
        ],
      ),
    });
    await loaded();
    const [open, gone, never] = [1, 2, 3].map((n) => document.getElementById(`verify-${n}`));
    expect(gone).toHaveTextContent('This is no longer on record.');
    for (const item of [open, never]) expect(item).not.toHaveTextContent('next decision');
  });

  it('is linked from the page that decides, for those who may record', async () => {
    stubAnswers();
    renderApp(`/snap/applications/${APPLICATION_ID}`);
    expect(await screen.findByRole('link', { name: 'Record answers and proof' })).toHaveAttribute(
      'href',
      APPLICATION_PATH,
    );
    cleanup();
    stubAnswers({ permissions: WORKER });
    renderApp(`/snap/applications/${APPLICATION_ID}`);
    await screen.findByRole('button', { name: 'Decide now' });
    expect(screen.queryByRole('link', { name: 'Record answers and proof' })).toBeNull();
  });

  it('asks a signed-out visitor to sign in and brings them back to the same question', async () => {
    const { asked } = stubAnswers();
    const { manager } = renderApp(`${PATH}/needed-2`, fakeManager());
    expect(await screen.findByText(/^Sign in to record answers/)).toBeInTheDocument();
    await userEvent.click(within(main()).getByRole('button', { name: 'Sign in' }));
    expect(manager.signinRedirect).toHaveBeenCalledWith(`${PATH}/needed-2`);
    expect(asked()).toEqual(BEFORE_SIGN_IN);
  });

  it.each([PATH, APPLICATION_PATH])('reads nothing for an assister at %s', async (path) => {
    const { reads } = stubAnswers({ permissions: ASSISTER });
    renderApp(path);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your account cannot record answers or proof. Only eligibility workers and supervisors can.',
    );
    expect(reads()).toEqual([]);
  });

  it.each([
    [PATH, 404, 'There is no decision with this number.'],
    [APPLICATION_PATH, 404, 'There is no application with this number.'],
    [APPLICATION_PATH, 422, 'There is no application with this number.'],
    [APPLICATION_PATH, 500, 'The answers on record could not be loaded.'],
  ])('explains %s with a %i', async (path, status, message) => {
    const gone = () => respond(status, { detail: 'x' });
    stubApi({
      permissions: RECORDER,
      get: {
        [`/v1/determinations/${DECISION_ID}`]: gone,
        [`/v1/snap/applications/${APPLICATION_ID}`]: gone,
      },
    });
    renderApp(path);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('explains records or a decision that cannot be loaded', async () => {
    show(PATH, { records: [null] });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The answers on record could not be loaded.',
    );
    cleanup();
    show(APPLICATION_PATH, { latest: uuid(117) });
    expect(await screen.findByRole('alert')).toHaveTextContent('The decision could not be loaded.');
  });
});

describe('privacy', () => {
  it('keeps nothing outside the page, and nothing in it after signing out', async () => {
    const { manager, queryClient } = show(`${PATH}/needed-2`);
    await screen.findByRole('form');
    const warned = () => {
      const event = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(warned()).toBe(false);
    await choose(/have a Social Security number/, 'Yes');
    await userEvent.type(screen.getByLabelText('Social Security number'), '000123456');
    expect(warned()).toBe(true);
    const cached = () =>
      JSON.stringify(
        queryClient
          .getQueryCache()
          .getAll()
          .map((q) => [q.queryKey, q.state.data]),
      );
    expect(cached()).not.toContain('000123456');
    act(() => manager.emitUnloaded());
    await waitFor(() => expect(cached()).not.toContain('Prueba'));
    expect(main()).not.toHaveTextContent('Prueba');
    expect(document.querySelector('input')).toBeNull();
    expect(localStorage).toHaveLength(0);
    expect(sessionStorage).toHaveLength(0);
    expect(JSON.stringify(window.history.state) + document.title).not.toMatch(/Prueba|0001/);
    expect(warned()).toBe(false);
  });

  it('names nobody and no subject in the address', async () => {
    stubAnswers();
    renderApp(`/determinations/${DECISION_ID}`);
    const links = await screen.findAllByRole('link');
    for (const { href } of links as HTMLAnchorElement[]) {
      expect(href).not.toContain(ANA);
      expect(href).not.toMatch(/ssn|disqualification|farm/);
    }
    expect(APPLICATION.people[0]?.person_id).toBe(ANA);
  });
});

describe('changes after the application (#182)', () => {
  const NEWCOMER = uuid(77);
  const type = (label: string | RegExp, text: string) =>
    userEvent.type(screen.getByLabelText(label), text);

  it('records someone who joined, and then names them', async () => {
    const joined = {
      person_id: NEWCOMER,
      given_name: 'Rosa',
      family_name: 'Prueba',
      birth_date: '2026-12-01',
      since: '2026-12-01',
      reported_on: '2026-12-02',
    };
    const { posts, container } = show(APPLICATION_PATH, {
      latest: null,
      joined: [[], [joined]],
      answers: [() => respond(201, { person_id: NEWCOMER })],
    });
    await loaded();
    expect(screen.queryByText(/joined on/)).toBeNull();
    await click('Someone joined the household');
    expect(form()).toHaveAccessibleName('Someone joined the household');
    expect(await axeViolations(container)).toEqual([]);

    await type('When did they join?', '2026-11-04');
    await click('Record that they joined');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('First name: Choose or enter an answer.');
    expect(alert).toHaveTextContent(/^.*When did they join\?: /);
    expect(posts()).toEqual([]);

    await type('First name', 'Rosa');
    await type('Last name', 'Prueba');
    await type('Date of birth', '2026-12-01');
    await select('Citizenship or immigration status', i18n.t('intake.citizenship.us_citizen'));
    await choose('Does this person have a disability?', 'No');
    await choose('Do they buy and cook food with the applicant?', 'Yes');
    await userEvent.clear(screen.getByLabelText('When did they join?'));
    await type('When did they join?', '2026-12-01');
    await click('Record that they joined');
    expect(posts()).toMatchObject([
      {
        url: `${API}/joined`,
        body: {
          given_name: 'Rosa',
          family_name: 'Prueba',
          birth_date: '2026-12-01',
          citizenship_status: 'us_citizen',
          disabled: false,
          eats_together: true,
          since: '2026-12-01',
        },
      },
    ]);
    expect(await screen.findByText(/^Recorded, for a later decision\./)).toBeInTheDocument();
    expect(await screen.findByText('Rosa Prueba joined on December 1, 2026')).toBeInTheDocument();
  });

  it('adds a new income for one person, from the day it began', async () => {
    const { posts } = show(APPLICATION_PATH, { latest: null });
    await loaded();
    await select('What is it about?', 'A new income');
    await select('Who is it about?', 'Luis Prueba');
    await click('Open the questions');
    expect(form()).toHaveAccessibleName('A new income: Luis Prueba');
    await type('Amount each time, before taxes', '100');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Type of income: Choose or enter an answer.',
    );
    expect(posts()).toEqual([]);

    await select('Type of income', 'Wages or salary');
    await select('How often is it received?', i18n.t('record.frequencies.monthly'));
    await type('Since when, if it changed later?', '2026-12-01');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()).toMatchObject([
      {
        url: `${API}/income`,
        body: {
          answers: { type: 'wages', amount: '100', frequency: 'monthly', person_id: LUIS },
          changed_on: '2026-12-01',
          version: null,
        },
      },
    ]);
  });

  it('ends an income from a day after the application, and keeps what was so', async () => {
    const pay = record('income', { type: 'wages', amount: '100', frequency: 'monthly' });
    const { posts, container } = show(APPLICATION_PATH, {
      latest: null,
      records: [[pay]],
      answers: [() => respond(200, { records: [{ ...pay, counts: false }] })],
    });
    await loaded();
    await click(/^It stopped: Income/);
    expect(form()).toHaveAccessibleName('It stopped');
    expect(await axeViolations(container)).toEqual([]);
    await type('First day it was no longer so', '2026-11-04');
    await click('Record that it stopped');
    expect(screen.getByRole('alert')).toHaveTextContent('First day it was no longer so');
    expect(posts()).toEqual([]);

    await userEvent.clear(screen.getByLabelText('First day it was no longer so'));
    await type('First day it was no longer so', '2026-12-15');
    await click('Record that it stopped');
    await screen.findByText(/^Recorded, for a later decision\./);
    expect(posts()).toMatchObject([
      {
        url: `${API}/income/${pay.record_id}/end`,
        body: { version: pay.version, ended_on: '2026-12-15' },
      },
    ]);
  });

  it('offers no end for what is a household answer, or already ends', async () => {
    const ended = record(
      'expenses',
      { type: 'rent', amount: '700', frequency: 'monthly' },
      { valid_to: '2026-12-01' },
    );
    show(APPLICATION_PATH, {
      latest: null,
      records: [[ended, record('household', { farmworker: false }, { person_id: null })]],
    });
    await loaded();
    expect(screen.queryByRole('button', { name: /^It stopped/ })).toBeNull();
  });

  it('shows what is on record on a later day', async () => {
    const later = record('income', { type: 'wages', amount: '100', frequency: 'monthly' });
    const { reads } = show(APPLICATION_PATH, {
      latest: null,
      later: { '2026-12-20': [later] },
    });
    await loaded();
    expect(main()).toHaveTextContent('the answers for the day the household applied');
    const day = screen.getByLabelText('Show what is on record on');
    await userEvent.clear(day);
    await userEvent.type(day, '2026-12-20');
    expect(await screen.findByText(/the answers for December 20, 2026/)).toBeInTheDocument();
    expect(reads()).toContain(`/api${RECORDS}?on=2026-12-20`);
    expect(await screen.findByRole('button', { name: /^It stopped: Income/ })).toBeInTheDocument();
  });
});

describe('what a resource is used for (#183)', () => {
  it('offers the uses of its kind, and whether a vehicle is licensed', async () => {
    const owners = [{ person_id: ANA, share: '1', can_access: true }];
    const car = record('resources', {
      type: 'vehicle',
      value: '9000',
      owed: '0',
      owners,
      use: null,
      licensed: null,
    });
    const { posts, container } = show(APPLICATION_PATH, { latest: null, records: [[car]] });
    await loaded();
    await click(/^Add or correct answers, or add proof: Resource/);
    const use = screen.getByLabelText('What is it used for?');
    const offered = within(use)
      .getAllByRole('option')
      .map((o) => o.textContent);
    expect(offered).toContain('The household lives in it');
    expect(offered).not.toContain('It is in probate'); // land only
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.selectOptions(
      use,
      'It is needed for long trips for work, not for the daily commute',
    );
    await choose('Is it licensed?', 'Yes');
    await choose('Is there proof?', 'Not yet');
    await click('Record');
    await screen.findByText(/^Recorded\./);
    expect(posts()[0]?.body.answers).toMatchObject({ use: 'work_travel', licensed: true });
  });

  it('asks no licence of land, and only the uses land can have', async () => {
    const owners = [{ person_id: ANA, share: '1', can_access: true }];
    const land = record('resources', {
      type: 'other_real_property',
      value: '4000',
      owed: '0',
      owners,
    });
    show(APPLICATION_PATH, { latest: null, records: [[land]] });
    await loaded();
    await click(/^Add or correct answers, or add proof: Resource/);
    expect(screen.queryByText('Is it licensed?')).toBeNull();
    const offered = within(screen.getByLabelText('What is it used for?'))
      .getAllByRole('option')
      .map((o) => o.textContent);
    expect(offered).toContain('It is in probate');
    expect(offered).not.toContain('The household lives in it');
  });
});
