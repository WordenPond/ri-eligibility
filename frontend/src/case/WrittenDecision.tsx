/** The decision on a hearing in the hearing officer's own words, which its notice quotes
 * (docs/architecture/appeals.md#notices, #47). A person writes it in each language it is given in:
 * nothing is translated by itself. */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { Button } from '../components/Button';
import { SelectField, TextAreaField } from '../components/fields';
import { SUPPORTED_LANGUAGES } from '../i18n';
import {
  complete,
  partsOf,
  writeDecision,
  type Draft,
  type HearingView,
  type WrittenPart,
} from '../lib/hearings';
import { problemOf } from './useRecords';

export function WrittenFields({
  id,
  parts,
  draft,
  onChange,
  language,
  onLanguage,
  languages,
}: {
  id: string;
  parts: WrittenPart[];
  draft: Draft;
  onChange: (draft: Draft) => void;
  language: string;
  onLanguage: (language: string) => void;
  /** The languages it can be written in now. */
  languages: string[];
}) {
  const { t } = useTranslation();
  return (
    <>
      <SelectField
        id={`${id}-language`}
        label={t('hearing.written.language')}
        value={language}
        onChange={onLanguage}
        options={SUPPORTED_LANGUAGES.filter((l) => languages.includes(l.code)).map((l) => ({
          value: l.code,
          label: l.label,
        }))}
      />
      {parts.map((part) => (
        <TextAreaField
          key={part}
          id={`${id}-${part}`}
          label={t(`hearing.written.${part}`)}
          hint={t(`hearing.written.${part}Hint`)}
          lang={language}
          value={draft[part] ?? ''}
          onChange={(words) => onChange({ ...draft, [part]: words })}
        />
      ))}
    </>
  );
}

/** What was written, by language, and a form to add a language or to correct one. */
export function WrittenDecisions({
  view,
  merits,
  onWritten,
}: {
  view: HearingView;
  merits: boolean;
  onWritten: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const all = SUPPORTED_LANGUAGES.map((l) => l.code as string);
  const missing = all.filter((code) => !view.written.some((w) => w.language === code));
  const [language, setLanguage] = useState(missing[0] ?? all[0] ?? '');
  const [draft, setDraft] = useState<Draft>({});
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const parts = partsOf(merits);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    const written = complete(draft, parts, language);
    if (!written) {
      setProblem('written_decision_required');
      return;
    }
    setSaving(true);
    setProblem(null);
    try {
      await writeDecision(view.request.id, written, user?.access_token as string);
      setDraft({});
      onWritten();
    } catch (error) {
      setProblem(problemOf(error));
    }
    setSaving(false);
  }

  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t('hearing.written.title')}</h2>
      {view.written.map((written) => (
        <details key={written.language} className="mb-2">
          <summary className="cursor-pointer font-semibold">
            {SUPPORTED_LANGUAGES.find((l) => l.code === written.language)?.label}
          </summary>
          <dl lang={written.language} className="pl-4">
            {parts
              .filter((part) => written[part])
              .map((part) => (
                <div key={part} className="mb-2">
                  <dt className="font-semibold">{t(`hearing.written.${part}`)}</dt>
                  <dd className="whitespace-pre-line">{written[part]}</dd>
                </div>
              ))}
          </dl>
        </details>
      ))}
      {missing.length > 0 && <p className="mb-4">{t('hearing.written.missing')}</p>}
      <details>
        <summary className="mb-2 cursor-pointer font-semibold">{t('hearing.written.add')}</summary>
        <form noValidate autoComplete="off" onSubmit={(event) => void submit(event)}>
          <p className="mb-4">{t('hearing.written.about')}</p>
          <WrittenFields
            id="hearing-text"
            parts={parts}
            draft={draft}
            onChange={setDraft}
            language={language}
            onLanguage={setLanguage}
            languages={all}
          />
          {problem && (
            <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
              {t([
                `hearing.officer.decide.problem.${problem}`,
                'hearing.officer.decide.problem.error',
              ])}
            </p>
          )}
          <Button type="submit" busy={saving}>
            {t('hearing.written.submit')}
          </Button>
        </form>
      </details>
    </section>
  );
}
