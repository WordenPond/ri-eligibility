/** Puts records and answers into the words of the page's language. */
import { useTranslation } from 'react-i18next';

import type { Words } from '../determination/useWords';
import type { Value } from '../lib/determinations';
import { longDate, money, monthOf } from '../lib/format';
import { ENGAGEMENT_HOURS, EXCLUSIONS } from '../lib/medicaidChecks';
import type { RequestName, SnapRecord } from '../lib/snapAnswers';
import { isSettled, toProve } from './draft';
import { isRequest } from './records';
import { ADDRESS_LINES, ownersOf, QUESTIONS, type Question } from './questions';

export type RecordWords = ReturnType<typeof useRecordWords>;

/** A name and a value to show. */
export type Line = [label: string, value: string];

export function useRecordWords(words: Words, applicant?: string) {
  const { t, i18n } = useTranslation();
  const { language, person } = words;
  const number = (value: Value) => Number(value).toLocaleString(language);
  const percent = (share: string) =>
    Number(share).toLocaleString(language, { style: 'percent', maximumFractionDigits: 2 });
  const access = (can: boolean | null) =>
    t(`record.access.${can === null ? 'unknown' : can ? 'yes' : 'no'}`);

  const date = (iso: string) => longDate(iso, language);
  // Living or eating with the applicant means something else if it is said of the applicant.
  const isApplicants = (kind: string, about?: string | null) =>
    !!applicant && about === applicant && i18n.exists(`record.ofApplicant.${kind}`);
  const title = (kind: string, about?: string | null) =>
    t(isApplicants(kind, about) ? `record.ofApplicant.${kind}.title` : `record.kinds.${kind}`);
  const label = (request: RequestName, name: string, about?: string | null) =>
    t(
      isApplicants(request, about)
        ? `record.ofApplicant.${request}.ask`
        : `record.ask.${request}.${name}`,
    );
  function hint(request: RequestName, name: string, about?: string | null): string | undefined {
    if (isApplicants(request, about)) return t(`record.ofApplicant.${request}.hint`);
    const key = `record.hints.${request}.${name}`;
    return i18n.exists(key) ? t(key) : undefined;
  }

  /** A choice. One that the form doesn't offer is never named: it can say what kind of place. */
  function choice(question: Question, value: string): string {
    if (!('words' in question)) return value;
    return question.values.includes(value)
      ? t(`${question.words}.${value}`)
      : t('record.notNamedHere');
  }

  function value(question: Question, given: Value): string {
    const list = Array.isArray(given) ? given : [];
    switch (question.kind) {
      case 'yesNo':
      case 'onlyYes':
        return t(given === true ? 'intake.yes' : 'intake.no');
      case 'choice':
        return choice(question, given as string);
      case 'several':
        return list.map((v) => choice(question, v as string)).join(', ') || t('explain.none');
      case 'months':
        return list.map((v) => monthOf(v as string, language)).join(', ') || t('explain.none');
      case 'date':
      case 'dateOrNone':
        return given === 'none' ? t('record.noDate') : date(given as string);
      case 'money':
        return money(given as string);
      case 'hours':
      case 'count':
        return number(given);
      case 'person':
        return person(given as string);
      case 'address': {
        const address = given as Record<string, string | null>;
        return ADDRESS_LINES.map((line) => address[line])
          .filter(Boolean)
          .join(', ');
      }
      case 'owners':
        return ownersOf(given)
          .map((o) => `${person(o.person_id)}: ${percent(o.share)}, ${access(o.can_access)}`)
          .join('; ');
      case 'ssn':
        return t('record.onFile');
    }
  }

  /** What a record says. Answers that nobody has given are left out. */
  function lines({ kind, answers, person_id }: SnapRecord, records: SnapRecord[]): Line[] {
    switch (kind) {
      case 'ssn':
        return [
          [
            t('record.kinds.ssn'),
            typeof answers.status === 'string'
              ? t(`record.ssnStatus.${answers.status}`)
              : t('record.onFile'),
          ],
        ];
      case 'disability-finding':
        return [[t('record.foundBy'), t(`explain.choices.${String(answers.determined_by)}`)]];
      case 'job':
        return answers.hours_per_week === null || answers.hours_per_week === undefined
          ? []
          : [[t('record.ask.income.hours_per_week'), number(answers.hours_per_week)]];
      case 'resource-ownership': {
        const of = records.find((r) => r.record_id === answers.resource_id);
        const type = of && QUESTIONS.resources.find((q) => q.name === 'type');
        return [
          ...(type ? [[t('record.ofWhat'), value(type, of.answers.type ?? null)] as Line] : []),
          [t('explain.names.share'), percent(answers.share as string)],
          [t('explain.names.can_access'), access(answers.can_access as boolean | null)],
        ];
      }
      case 'stay':
      case 'pregnancy':
        return [];
      case 'medicare':
        return typeof answers.premium_free === 'boolean'
          ? [
              [
                t('person.records.premiumFree'),
                t(answers.premium_free ? 'intake.yes' : 'intake.no'),
              ],
            ]
          : [];
      case 'level-of-care':
        return [
          [t('ltss.apply.fields.level'), t(`ltss.apply.care.levels.${String(answers.level)}`)],
          [
            t('person.records.assessedBy'),
            t(`person.records.assessors.${String(answers.assessed_by)}`),
          ],
          ...(answers.assessed_on
            ? [[t('ltss.apply.fields.assessed_on'), date(answers.assessed_on as string)] as Line]
            : []),
        ];
      case 'asset-transfer':
        return [
          ...(['equity_value', 'received', 'returned'] as const).map((name): Line => [
            t(`ltss.apply.fields.transfers.${name}`),
            money(answers[name] as string),
          ]),
          ...(answers.exemption
            ? [
                [
                  t('ltss.apply.fields.transfers.exemption'),
                  t(`ltss.apply.transfers.exemptions.${String(answers.exemption)}`),
                ] as Line,
              ]
            : []),
        ];
      case 'community-engagement': {
        const hours = ENGAGEMENT_HOURS.filter((name) => answers[name] != null);
        const hardship = (answers.hardship ?? []) as string[];
        const of = (choice: string) => t(`explain.choices.${choice}`);
        return [
          ...hours.map((name): Line => [t(`engagement.${name}`), number(answers[name] ?? null)]),
          ...(answers.education
            ? [[t('engagement.education'), of(answers.education as string)] as Line]
            : []),
          ...(hardship.length
            ? [[t('engagement.hardship'), hardship.map(of).join(', ')] as Line]
            : []),
        ];
      }
      case 'community-engagement-exclusion':
        return EXCLUSIONS.filter((name) => answers[name] != null).map((name): Line => [
          t(`engagement.exclusion.${name}`),
          t(answers[name] ? 'intake.yes' : 'intake.no'),
        ]);
      case 'death':
        return [
          [
            t('person.death.reportedBy'),
            t(`person.death.reporters.${String(answers.reported_by)}`),
          ],
        ];
      default:
        return QUESTIONS[kind].flatMap((q): Line[] => {
          const given = answers[q.name];
          return given === null || given === undefined
            ? []
            : [[label(kind, q.name, person_id), value(q, given)]];
        });
    }
  }

  /** The names of answers on a record. An ownership has no request of its own. */
  const namesOf = ({ kind, person_id }: SnapRecord, answers: string[]) =>
    answers
      .map((name) =>
        isRequest(kind)
          ? label(kind, name, person_id)
          : t([`explain.names.${name}`, `record.kinds.${kind}`]),
      )
      .join('; ');

  /** Which answers of a record are proved and which aren't, where that differs among them. */
  function proofOfEach(record: SnapRecord): string[] {
    const { verification, without_proof, proved } = record;
    const say = (key: string, names: string[]) =>
      names.length ? [t(`record.${key}`, { names: namesOf(record, names) })] : [];
    if (isSettled(record)) return say('onTheirWord', without_proof);
    const isContradicted = verification === 'discrepant';
    const open = proved.length || isContradicted ? toProve(record) : [];
    return [...say('proved', proved), ...say(isContradicted ? 'stillToProve' : 'notProved', open)];
  }

  const source = (name: string) => t([`record.sources.${name}`, 'record.sources.other']);

  /** How far a record is verified, who says so, and who contradicts it. */
  function standing(record: SnapRecord): string {
    const said = t(`explain.verification.${record.verification}`);
    const { contradicted_by: by, contradicted_on: on } = record;
    if (record.verification === 'discrepant' && by)
      return on
        ? t('record.contradictedOn', { source: source(by), date: date(on) })
        : t('record.contradictedBy', { source: source(by) });
    return record.reported_on
      ? t('record.standing', {
          standing: said,
          source: source(record.source),
          date: date(record.reported_on),
        })
      : t('record.standingOnly', { standing: said, source: source(record.source) });
  }

  /** What a record is called, so that two of a kind can be told apart. */
  function headline(record: SnapRecord): string {
    const { kind, answers, person_id } = record;
    if (kind === 'medicare')
      return t('person.records.medicarePart', { part: String(answers.part).toUpperCase() });
    if (kind === 'asset-transfer')
      return t('person.records.transferOn', { date: date(record.valid_from) });
    if (kind === 'community-engagement')
      return t('person.records.engagementIn', { month: monthOf(record.valid_from, language) });
    if (kind === 'death') return t('person.records.diedOn', { date: date(record.valid_from) });
    if (kind === 'stay')
      return record.valid_to
        ? t('record.stayUntil', { from: date(record.valid_from), to: date(record.valid_to) })
        : t('record.staySince', { from: date(record.valid_from) });
    const type = kind in QUESTIONS && QUESTIONS[kind as RequestName].find((q) => q.name === 'type');
    return type && answers.type
      ? `${title(kind)}: ${value(type, answers.type)}`
      : title(kind, person_id);
  }

  return {
    t,
    i18n,
    applicant,
    headline,
    language,
    person,
    date,
    title,
    label,
    hint,
    value,
    lines,
    source,
    standing,
    proofOfEach,
  };
}
