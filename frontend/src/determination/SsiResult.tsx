import { Link } from 'react-router-dom';

import { DemoTag } from '../components/Demo';
import type { Determination, NoticeDelivery, OpenFact, Outcome } from '../lib/determinations';
import { dayBefore, longDate, moment, money, monthOf } from '../lib/format';
import {
  namedPeople,
  PROGRAMS,
  type EligibilityGroup,
  type MedicaidKind,
  type SsiApplication,
} from '../lib/ssiApplications';
import { Deliveries } from './Deliveries';
import { detailOf, stepWithReason } from './explain';
import { Explanation } from './Explanation';
import { Drafts, Section, Table } from './Result';
import { useWords, type Words } from './useWords';

const LOOK: Record<Outcome, string> = {
  pass: 'border-green-800 bg-green-50',
  fail: 'border-red-800 bg-red-50',
  unknown: 'border-amber-700 bg-amber-50',
  pending_verification: 'border-amber-700 bg-amber-50',
};

function Facts({ facts, words }: { facts: OpenFact[]; words: Words }) {
  return (
    <ul className="list-disc pl-6">
      {facts.map((f) => (
        <li key={`${f.fact} ${f.person} ${f.fact_id}`}>
          {words.fact(f.fact)}
          {f.person && ` (${words.person(f.person)})`}
        </li>
      ))}
    </ul>
  );
}

/** A decision about one person and one month, under a Medicare Savings Program (msp.md),
 * Medicaid for elders and adults with disabilities (abd.md), long-term services and supports
 * (ltss.md) or MAGI Medicaid (magi.md). A value that doesn't apply to the
 * program is absent, and its row is left out. */
export function SsiResult({
  kind,
  determination,
  application,
  person,
  deliveries,
}: {
  kind: MedicaidKind;
  determination: Determination;
  application: SsiApplication;
  /** Who was decided, by person id. */
  person: string;
  deliveries: NoticeDelivery[];
}) {
  const words = useWords(namedPeople(application));
  const { t, language } = words;
  const { outcome, values: v, dates, trace, demo } = determination;
  const group = (g: EligibilityGroup) => t(`ssi.groups.${g}`);
  const groups = (list?: EligibilityGroup[]) =>
    list?.length ? list.map(group).join(', ') : undefined;
  const date = (iso: string) => longDate(iso, language);

  // Not decided, there is a notice only when it asks for something.
  const hasNotice =
    outcome === 'pass' ||
    outcome === 'fail' ||
    v.renewal_form_asked ||
    v.community_engagement_asked;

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
        <p>
          {t([`${kind}.result.outcome.${outcome}`, `ssi.result.outcome.${outcome}`], {
            name: words.person(person),
          })}
        </p>
        {demo && (
          <Drafts
            figures={determination.draft_parameters}
            words={words}
            text={`${kind}.result.demo`}
          />
        )}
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

      {determination.facts_needed.length > 0 && (
        <Section title={t('result.needed.title')}>
          <p className="mb-2">{t('result.needed.text')}</p>
          <Facts facts={determination.facts_needed} words={words} />
        </Section>
      )}

      {determination.facts_to_verify.length > 0 && (
        <Section title={t('result.verify.title')}>
          <Facts facts={determination.facts_to_verify} words={words} />
        </Section>
      )}

      <Section title={t('result.about.title')} demo={demo && outcome === 'pass'}>
        <Table
          rows={[
            [t('ssi.result.person'), words.person(person)],
            [t('msp.result.group'), v.msp_group ? group(v.msp_group) : undefined],
            [t('magi.result.group'), v.coverage_group ? group(v.coverage_group) : undefined],
            [
              t('ssi.result.through'),
              outcome === 'pass' && !!v.period_end && date(dayBefore(v.period_end)),
            ],
            [t('msp.result.eligible'), groups(v.eligible_groups)],
            [t('ssi.result.renewalDue'), !!v.renewal_respond_by && date(v.renewal_respond_by)],
            [t('magi.result.documentsDue'), !!v.documents_due && date(v.documents_due)],
            [
              t('magi.result.statusDue'),
              !!v.reasonable_opportunity_ends && date(v.reasonable_opportunity_ends),
            ],
            [
              t('magi.result.engagement'),
              !!v.community_engagement &&
                words.value(v.community_engagement, 'community_engagement'),
            ],
            [
              t('magi.result.engagementMonths'),
              !!v.community_engagement_months?.length &&
                words.value(v.community_engagement_months, 'community_engagement_months'),
            ],
            [
              t('magi.result.engagementExcluded'),
              !!v.community_engagement_excluded_as?.length &&
                words.value(v.community_engagement_excluded_as, 'community_engagement_excluded_as'),
            ],
            [
              t('magi.result.engagementDue'),
              !!v.community_engagement_due && date(v.community_engagement_due),
            ],
            [t('msp.result.undecided'), groups(v.undecided_groups)],
            [t('ssi.result.income'), v.countable_income && money(v.countable_income)],
            [t('ssi.result.limit'), v.ead_income_limit && money(v.ead_income_limit)],
            [t('ltss.result.penaltyEnd'), !!v.penalty_end && date(v.penalty_end)],
            [t('ltss.result.share'), !!v.patient_share && money(v.patient_share)],
            [
              t('ltss.result.carried'),
              !!v.medical_expenses_carried_forward && money(v.medical_expenses_carried_forward),
            ],
            [
              t('ssi.result.monthsBefore'),
              v.months_before_application !== undefined && String(v.months_before_application),
            ],
            [t('result.about.applied'), date(dates.application_date)],
            [t('result.about.month'), monthOf(dates.benefit_month, language)],
            [t('result.about.decided'), moment(determination.created_at, language)],
            [t('result.about.number'), determination.determination_id],
          ]}
        />
      </Section>

      <Section title={t('result.next.title')}>
        <ul className="list-disc pl-6">
          {hasNotice && (
            <li>
              <Link
                to={`/determinations/${determination.determination_id}/notice`}
                className="underline"
              >
                {t('ssi.result.notice')}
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
          )}
          <li>
            <Link
              to={`${PROGRAMS[kind].path}/${determination.application_id}`}
              className="underline"
            >
              {t('result.next.again')}
            </Link>
          </li>
        </ul>
      </Section>

      <Explanation trace={trace} words={words} />
    </>
  );
}
