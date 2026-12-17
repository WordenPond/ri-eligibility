import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import { DemoTag } from '../components/Demo';
import type {
  Determination,
  HouseholdChoice,
  NoticeDelivery,
  OpenFact,
  Outcome,
} from '../lib/determinations';
import { longDate, moment, money, monthOf } from '../lib/format';
import type { SnapApplication } from '../lib/snapApplications';
import { Deliveries } from './Deliveries';
import { detailOf, onRecord, parseName, stepWithReason } from './explain';
import { Explanation } from './Explanation';
import { OpenFactName } from './OpenFactName';
import { slug, useWords, type Words } from './useWords';

const LOOK: Record<Outcome, string> = {
  pass: 'border-green-800 bg-green-50',
  fail: 'border-red-800 bg-red-50',
  unknown: 'border-amber-700 bg-amber-50',
  pending_verification: 'border-amber-700 bg-amber-50',
};

export function Section({
  title,
  demo = false,
  children,
}: {
  title: string;
  demo?: boolean;
  children: ReactNode;
}) {
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">
        {demo && <DemoTag />}
        {title}
      </h2>
      {children}
    </section>
  );
}

/** Names and values, without those that are not known. */
export function Table({ rows }: { rows: [label: string, value: string | false | undefined][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[auto_1fr]">
      {rows.map(
        ([label, value]) =>
          value && (
            <div key={label} className="contents">
              <dt className="font-semibold">{label}</dt>
              <dd className="mb-2 sm:mb-0">{value}</dd>
            </div>
          ),
      )}
    </dl>
  );
}

function OpenFacts({
  facts,
  determination,
  words,
}: {
  facts: OpenFact[];
  determination: Determination;
  words: Words;
}) {
  const { t } = words;
  const about = [...new Set(facts.map((f) => f.person))];
  return (
    <ul>
      {about.map((person) => (
        <li key={person} className="mb-2">
          <strong>{person ? words.person(person) : t('result.wholeHousehold')}</strong>
          <ul className="list-disc pl-6">
            {facts
              .filter((f) => f.person === person)
              .map((f) => {
                const known = onRecord(determination.trace, f);
                return (
                  <li key={`${f.fact} ${f.fact_id}`}>
                    <OpenFactName fact={f} determination={determination} words={words} />
                    {known && ` (${words.value(known.value, parseName(known.name).name)})`}
                    {f.not_recordable_yet && ` ${t('record.notYetPossible')}`}
                  </li>
                );
              })}
          </ul>
        </li>
      ))}
    </ul>
  );
}

/** What it would bring to include a foster child or a boarder, so that the household can choose. */
function Choices({ choices, words }: { choices: HouseholdChoice[]; words: Words }) {
  const { t, person } = words;
  const brings = ({ outcome, monthly_allotment: monthly }: HouseholdChoice) => {
    const known = outcome === 'pending_verification' && monthly ? 'ifVerified' : outcome;
    return t(`result.choices.${known}`, { amount: monthly && money(monthly) });
  };
  return (
    <>
      <p className="mb-2">{t('result.choices.text')}</p>
      <Table
        rows={choices.map((choice) => [
          choice.included.length
            ? t('result.choices.included', { names: choice.included.map(person).join(', ') })
            : t('result.choices.nobody'),
          brings(choice),
        ])}
      />
    </>
  );
}

/** What a decision made in DEMO MODE is, and the figures that make it one. `text` says what it
 * is in the words of its program. */
export function Drafts({
  figures,
  words: { t },
  text = 'demo.decision',
}: {
  figures: string[];
  words: Words;
  text?: string;
}) {
  return (
    <div className="mt-2">
      <p className="font-semibold">{t(text)}</p>
      <details className="text-sm">
        <summary className="cursor-pointer">{t('demo.figures', { n: figures.length })}</summary>
        <ul className="list-disc pl-6">
          {figures.map((id) => (
            <li key={id}>{t(`explain.figures.${slug(id)}`, { defaultValue: id })}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

export function Result({
  determination,
  application,
  deliveries,
}: {
  determination: Determination;
  application: SnapApplication;
  deliveries: NoticeDelivery[];
}) {
  const people = application.people.map((p) => ({ ...p, id: p.person_id }));
  const words = useWords(people);
  const { t, language } = words;
  const { outcome, values: v, dates, trace, demo } = determination;
  const approved = outcome === 'pass';
  const monthly = v.monthly_allotment;
  const without = v.monthly_allotment_without_unverified;
  const ifVerified = v.monthly_allotment_if_verified;
  // With both, `monthly` leaves out what isn't verified. With one, it counts what was reported, but
  // turns nobody down over an answer when another source has different information.
  const provisional = monthly && ifVerified ? 'leftOutText' : 'provisionalText';
  // One that isn't verified counts against nobody, so it is in none of the amounts.
  const disqualification = determination.facts_to_verify.some(
    (f) => f.fact === 'disqualifications',
  );
  const postponed = v.postponed_proof_due_by;
  // All that keeps a household from getting benefits before the rest is verified.
  const identity =
    !approved &&
    [...determination.facts_needed, ...determination.facts_to_verify].some(
      (f) => f.fact === 'identity',
    );
  const missing = outcome === 'unknown' ? 'text' : postponed ? 'later' : 'expeditedOnly';
  const toVerify = postponed ? 'postponed' : approved ? 'leftOut' : 'title';
  const date = (iso: string) => longDate(iso, language);
  const dollars = (amount?: string | null) => (amount ? money(amount) : undefined);
  const roles = v.member_roles;
  const role = (id: string) =>
    !approved && roles?.[id] === 'member' ? 'counted' : (roles?.[id] ?? 'apart');

  const reason = (code: string) => {
    const step = stepWithReason(trace, code);
    const detail = step && detailOf(step);
    return (
      <>
        {t(`explain.reasons.${code}`)}
        {detail && ` (${words.detail(detail)})`} <span className="text-sm">[{code}]</span>
      </>
    );
  };

  return (
    <>
      <div className={`mb-6 border-l-8 p-4 ${LOOK[outcome]}`}>
        <h2 className="text-xl font-bold">
          {demo && <DemoTag />}
          {t(`result.outcome.${outcome}.title`)}
        </h2>
        <p>{t(`result.outcome.${outcome}.text`)}</p>
        {demo && <Drafts figures={determination.draft_parameters} words={words} />}
      </div>

      {determination.reason_codes.length > 0 && (
        <Section title={t('result.why')}>
          <ul className="list-disc pl-6">
            {determination.reason_codes.map((code) => (
              <li key={code}>{reason(code)}</li>
            ))}
          </ul>
        </Section>
      )}

      {(postponed || identity) && (
        <Section title={t('result.sooner.title')}>
          <p>{t(`result.sooner.${postponed ? 'text' : 'identity'}`)}</p>
          {postponed && v.certification_end && (
            <p className="mt-2">
              {t('result.sooner.due', { due: date(postponed), end: date(v.certification_end) })}
            </p>
          )}
        </Section>
      )}

      {determination.facts_needed.length > 0 && (
        <Section title={t('result.needed.title')}>
          <p className="mb-2">{t(`result.needed.${missing}`)}</p>
          <OpenFacts
            facts={determination.facts_needed}
            determination={determination}
            words={words}
          />
        </Section>
      )}

      {v.household_choices && (
        <Section title={t('result.choices.title')} demo={demo}>
          <Choices choices={v.household_choices} words={words} />
        </Section>
      )}

      {determination.facts_to_verify.length > 0 && (
        <Section title={t(`result.verify.${toVerify}`)}>
          <OpenFacts
            facts={determination.facts_to_verify}
            determination={determination}
            words={words}
          />
        </Section>
      )}

      {determination.facts_without_effect.length > 0 && (
        <Section title={t('result.withoutEffect.title')}>
          <p className="mb-2">{t('result.withoutEffect.text')}</p>
          <OpenFacts
            facts={determination.facts_without_effect}
            determination={determination}
            words={words}
          />
        </Section>
      )}

      {(monthly ?? ifVerified ?? without) && (
        <Section title={t(`result.benefits.${approved ? 'title' : 'provisional'}`)} demo={demo}>
          {!approved && (monthly ?? ifVerified) && (
            <p className="mb-2">{t(`result.benefits.${provisional}`)}</p>
          )}
          {disqualification && <p className="mb-2">{t('result.benefits.disqualification')}</p>}
          <Table
            rows={[
              [
                // Nobody gets it "each month" when only part of one month is paid.
                t(`result.benefits.${v.certification_months === 1 ? 'wholeMonth' : 'monthly'}`),
                dollars(monthly ?? ifVerified),
              ],
              [t('result.benefits.without'), dollars(without)],
              [t('result.benefits.ifVerified'), !!monthly && dollars(ifVerified)],
              [
                t('result.benefits.first', { month: monthOf(dates.benefit_month, language) }),
                // The period starts later only after a delay the household caused (#132).
                v.certification_start && v.certification_start > dates.benefit_month
                  ? t('result.benefits.householdDelay')
                  : v.issued_with_next_month
                    ? t('result.benefits.withNext', { amount: dollars(v.initial_month_allotment) })
                    : dollars(v.initial_month_allotment),
              ],
              [
                t('result.benefits.period'),
                v.certification_start &&
                  v.certification_end &&
                  t('explain.period', {
                    from: date(v.certification_start),
                    to: date(v.certification_end),
                  }),
              ],
              [
                t('result.benefits.interim'),
                !!v.interim_report_month && monthOf(v.interim_report_month, language),
              ],
              [t('result.benefits.reportOver'), dollars(v.report_income_over)],
            ]}
          />
        </Section>
      )}

      {outcome === 'pending_verification' && !monthly && !ifVerified && (
        <Section title={t('result.benefits.provisional')}>
          <p>{t(`result.benefits.${disqualification ? 'noneYet' : 'none'}`)}</p>
        </Section>
      )}

      {roles && (
        <Section title={t('result.people')}>
          <ul className="list-disc pl-6">
            {people.map(({ id }) => (
              <li key={id} className="mb-1">
                <strong>{words.person(id)}</strong>: {t(`result.roles.${role(id)}`)}
                {v.members_until?.[id] &&
                  ` ${t('result.until', { date: date(v.members_until[id]) })}`}
                {v.ineligible_members?.[id] && (
                  <ul className="list-disc pl-6">
                    {v.ineligible_members[id].map((code) => (
                      <li key={code}>{reason(code)}</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section title={t('result.about.title')}>
        <Table
          rows={[
            [
              t('result.about.expedited'),
              v.expedited !== undefined &&
                (v.benefits_due_by
                  ? t('result.about.dueBy', { date: date(v.benefits_due_by) })
                  : words.value(v.expedited, '')),
            ],
            [t('explain.names.gross_income'), dollars(v.gross_income)],
            [t('explain.names.net_income'), dollars(v.net_income)],
            [t('result.about.applied'), date(dates.application_date)],
            [t('result.about.month'), monthOf(dates.benefit_month, language)],
            [t('result.about.decided'), moment(determination.created_at, language)],
            [t('result.about.number'), determination.determination_id],
          ]}
        />
      </Section>

      {outcome !== 'fail' && (
        <Section title={t('result.notChecked.title')}>
          <p>{t('result.notChecked.text')}</p>
        </Section>
      )}

      <Section title={t('result.next.title')}>
        <ul className="list-disc pl-6">
          <li>
            <Link
              to={`/determinations/${determination.determination_id}/notice`}
              className="underline"
            >
              {t('result.next.notice')}
            </Link>
            <div className="mt-1">
              <span className="font-semibold">{t('notice.given.title')}: </span>
              {deliveries.length > 0 ? (
                <Deliveries deliveries={deliveries} />
              ) : (
                <span>{t('notice.given.none')}</span>
              )}
            </div>
          </li>
          <li>
            <Link to={`/snap/applications/${determination.application_id}`} className="underline">
              {t('result.next.again')}
            </Link>
          </li>
        </ul>
      </Section>

      <Explanation trace={trace} words={words} />
    </>
  );
}
