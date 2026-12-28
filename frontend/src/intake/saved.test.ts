import { describe, expect, it } from 'vitest';

import type { OpenedDraft } from '../lib/applicationDrafts';
import { emptyDraft } from './draft';
import { FORMAT, restore, toSave } from './saved';
import { twoPeople } from '../test/intake';

const KEY = '00000000-0000-4000-8000-000000000042';
const opened = (content: Record<string, unknown>, form: 'one' | 'snap' = 'snap'): OpenedDraft => ({
  submission_key: KEY,
  form,
  version: 3,
  application_date: '2026-12-01',
  names: [],
  created_at: '2026-12-01T15:00:00Z',
  saved_at: '2026-12-02T15:00:00Z',
  saved_by_you: false,
  content,
});

describe('saving to finish later', () => {
  it('sends everything typed, with the names and the date for the list', () => {
    const draft = { ...twoPeople(), application_date: '2026-11-03' };
    const save = toSave(draft, 'income', true, 2);
    expect(save).toEqual({
      form: 'snap',
      version: 2,
      application_date: '2026-11-03',
      names: [
        { given_name: 'Ana', family_name: 'Prueba' },
        { given_name: 'Luis', family_name: 'Prueba' },
      ],
      content: { format: FORMAT, draft, step: 'income', reviewed: true },
    });
  });

  it('keeps the voluntary answers when opened again (#50)', () => {
    const about = {
      p1: { phone: '401 555 0123', phone_kind: 'cell', race: 'chinese,other', race_other: 'X' },
      p2: { hearing: 'no', sex_at_birth: 'male' },
    };
    const draft = { ...twoPeople(), form: 'one' as const, about };
    // As the API gives it back: the same JSON, read again.
    const content = JSON.parse(JSON.stringify(toSave(draft, 'about', false, 1).content)) as Record<
      string,
      unknown
    >;
    const again = restore('one', opened(content, 'one'));
    expect(again?.draft.about).toEqual(about);
    expect(again?.step).toBe('about');
  });

  it('leaves out a date that is not one yet', () => {
    for (const date of ['', '2026-1', '2026-13-45']) {
      const draft = { ...emptyDraft('one'), application_date: date };
      expect(toSave(draft, 'people', false, 0).application_date).toBeNull();
    }
  });

  it('takes up what was saved, where it was left, with the draft key', () => {
    const draft = { ...twoPeople(), submission_key: 'another key' };
    const back = restore('snap', opened({ format: FORMAT, draft, step: 'income', reviewed: true }));
    expect(back).toEqual({
      draft: { ...draft, submission_key: KEY },
      step: 'income',
      reviewed: true,
    });
  });

  it('starts empty what a later form asks and the save does not have', () => {
    const older = Object.fromEntries(
      Object.entries(twoPeople()).filter(([name]) => name !== 'household'),
    );
    const back = restore('snap', opened({ format: FORMAT, draft: older, step: 'nowhere' }));
    expect(back?.draft.household).toEqual({});
    expect(back?.step).toBe('people');
    expect(back?.reviewed).toBe(false);
  });

  it('starts at the first step if the saved one is not asked any more', () => {
    const draft = { ...emptyDraft('one'), people: twoPeople().people };
    // Expenses are asked only with SNAP, which nobody has asked for.
    const back = restore('one', opened({ format: FORMAT, draft, step: 'expenses' }, 'one'));
    expect(back?.step).toBe('people');
  });

  it('refuses a save it cannot read', () => {
    const draft = twoPeople();
    const ok = { format: FORMAT, draft, step: 'people' };
    expect(restore('one', opened(ok))).toBeNull(); // the other form
    expect(restore('snap', opened({ ...ok, format: FORMAT + 1 }))).toBeNull();
    expect(restore('snap', opened({ ...ok, draft: [] }))).toBeNull();
    expect(restore('snap', opened({ ...ok, draft: { ...draft, form: 'one' } }))).toBeNull();
    expect(restore('snap', opened({ ...ok, draft: { ...draft, people: [] } }))).toBeNull();
  });
});
