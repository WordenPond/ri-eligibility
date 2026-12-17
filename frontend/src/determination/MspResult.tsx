import { Link } from 'react-router-dom';

import { DemoTag } from '../components/Demo';
import type { Determination, NoticeDelivery, OpenFact, Outcome } from '../lib/determinations';
import { dayBefore, longDate, moment, monthOf } from '../lib/format';
import { namedPeople, type MspApplication, type MspGroup } from '../lib/mspApplications';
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

/** A Medicare Savings Program decision about one person and one month: docs/architecture/msp.md. */
export function MspResult({
  determination,
  application,
  person,
  deliveries,
}: {
  determination: Determination;
  application: MspApplication;
  /** Who was decided, by person id. */
  person: string;
  deliveries: NoticeDelivery[];
}) {
  const words = useWords(namedPeople(application));
  const { t, language } = words;
  const { outcome, values: v, dates, trace, demo } = determination;
  const group = (g: MspGroup) => t(`msp.groups.${g}`);
  const groups = (list?: MspGroup[]) => (list?.length ? list.map(group).join(', ') : undefined);
  const date = (iso: string) => longDate(iso, language);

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
        <p>{t(`msp.result.outcome.${outcome}`, { name: words.person(person) })}</p>
        {demo && (
          <Drafts figures={determination.draft_parameters} words={words} text="msp.result.demo" />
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
            [t('msp.result.person'), words.person(person)],
            [t('msp.result.group'), v.msp_group ? group(v.msp_group) : undefined],
            [
              t('msp.result.through'),
              outcome === 'pass' && !!v.period_end && date(dayBefore(v.period_end)),
            ],
            [t('msp.result.eligible'), groups(v.eligible_groups)],
            [t('msp.result.undecided'), groups(v.undecided_groups)],
            [t('result.about.applied'), date(dates.application_date)],
            [t('result.about.month'), monthOf(dates.benefit_month, language)],
            [t('result.about.decided'), moment(determination.created_at, language)],
            [t('result.about.number'), determination.determination_id],
          ]}
        />
      </Section>

      <Section title={t('result.next.title')}>
        <ul className="list-disc pl-6">
          {(outcome === 'pass' || outcome === 'fail') && (
            <li>
              <Link
                to={`/determinations/${determination.determination_id}/notice`}
                className="underline"
              >
                {t('msp.result.notice')}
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
            <Link to={`/msp/applications/${determination.application_id}`} className="underline">
              {t('result.next.again')}
            </Link>
          </li>
        </ul>
      </Section>

      <Explanation trace={trace} words={words} />
    </>
  );
}
