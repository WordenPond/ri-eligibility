/** The reports for supervisors (ADR 0012, #332, #333): totals, never about a person, counted by the
 * `reports` worker when asked for and kept (#399).
 * docs/architecture/reports.md. What belongs to a federal form is shown as the API gives it, in
 * the form's English; our own measures have words in both languages. */
import { useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams, useSearchParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { privateKey, usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { SelectField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { PeriodForm } from '../components/PeriodForm';
import { Table } from '../components/Table';
import { longDate, moment, monthOf, todayInRhodeIsland } from '../lib/format';
import {
  askReport,
  getReport,
  isAsked,
  lastDays,
  monthsOver,
  quartersOver,
  REPORT_NAMES,
  REPORTS,
  type Asked,
  type Caseload,
  type Compliance,
  type Form,
  type Measure,
  type ProgramCaseload,
  type Report,
  type ReportName,
} from '../lib/reports';

const CELL = 'py-2 pr-4 align-top';
// How often to look again while a report is being counted, in milliseconds.
const WAIT = 5000;

function useWords() {
  const { t, i18n } = useTranslation();
  const { language } = i18n;
  const number = (value: number | null) =>
    value === null
      ? t('reports.nothing')
      : new Intl.NumberFormat(language, { maximumFractionDigits: 1 }).format(value);
  const rate = (value: number | null) =>
    value === null
      ? t('reports.nothing')
      : new Intl.NumberFormat(language, { style: 'percent', maximumFractionDigits: 1 }).format(
          value,
        );
  /** Our words for something the API names or, if there are none yet, its own in English. */
  const ours = (key: string, english: string) =>
    i18n.exists(key) ? t(key) : <span lang="en">{english}</span>;
  return { t, language, number, rate, ours };
}

/** One of the periods that are over. */
function ChooseForm({
  label,
  options,
  value,
}: {
  label: string;
  options: { value: string; label: string }[];
  value: string;
}) {
  const { t } = useTranslation();
  const [, setParams] = useSearchParams();
  const [chosen, setChosen] = useState(value);
  function show(event: FormEvent) {
    event.preventDefault();
    setParams({ period: chosen });
  }
  return (
    <form onSubmit={show} className="mb-6" aria-label={t('reports.which')}>
      <SelectField
        id="period"
        label={label}
        hint={t('reports.overHint')}
        value={chosen}
        onChange={setChosen}
        options={options}
      />
      <Button primary type="submit">
        {t('reports.show')}
      </Button>
    </form>
  );
}

/** The period in the address, so that a link or a reload shows the same one: what to ask the API
 * for, and the form that changes it. A month or quarter that isn't offered is the latest one. */
function usePeriod(name: ReportName): { asked: Record<string, string>; form: ReactNode } {
  const { t, language } = useWords();
  const [params] = useSearchParams();
  const today = todayInRhodeIsland();
  const kind = REPORTS[name];
  if (kind === 'days') {
    const usual = lastDays(today);
    const since = params.get('since') || usual.since;
    const until = params.get('until') || usual.until;
    return {
      asked: { since, until },
      form: <PeriodForm key={`${since}-${until}`} since={since} until={until} />,
    };
  }
  const offered = kind === 'month' ? monthsOver(today) : quartersOver(today);
  const wanted = params.get('period') ?? '';
  const period = offered.includes(wanted) ? wanted : (offered[0] as string);
  const [year, part] = period.split('-') as [string, string];
  const label = (value: string) => {
    if (kind === 'month') return monthOf(`${value}-01`, language);
    const [fiscal, quarter] = value.split('-');
    return t('reports.quarter', { year: fiscal, quarter });
  };
  return {
    asked:
      kind === 'month'
        ? { year, month: String(Number(part)) }
        : { fiscal_year: year, quarter: part },
    form: (
      <ChooseForm
        key={period}
        label={t(`reports.choose.${kind}`)}
        options={offered.map((value) => ({ value, label: label(value) }))}
        value={period}
      />
    ),
  };
}

/** What every report says of itself. */
function About({ report }: { report: Report }) {
  const { t, language } = useWords();
  return (
    <div className="mb-6">
      <p className="mb-2 font-semibold">
        {t('supervisor.period.shown', {
          since: longDate(report.since, language),
          until: longDate(report.until, language),
        })}
      </p>
      <p className="mb-2">{t('reports.asOf', { at: moment(report.as_of, language) })}</p>
      {report.counted_at && (
        <p className="mb-2">
          {t('reports.countedAt', { at: moment(report.counted_at, language) })}
        </p>
      )}
      {report.preparing && (
        <p role="status" className="mb-2 font-semibold">
          {t('reports.preparingNewer')}
        </p>
      )}
      {report.demo && (
        <p className="mb-2 border-l-8 border-amber-700 bg-amber-50 p-3">{t('reports.demo')}</p>
      )}
      {report.demo_decisions_left_out > 0 && (
        <p className="mb-2">{t('reports.leftOut', { count: report.demo_decisions_left_out })}</p>
      )}
    </div>
  );
}

const CASELOAD: [string, (p: ProgramCaseload, w: ReturnType<typeof useWords>) => string][] = [
  ['filed', (p, w) => w.number(p.applications_filed)],
  ['waiting', (p, w) => w.number(p.applications_waiting)],
  ['decided', (p, w) => w.number(p.decided)],
  ['approved', (p, w) => w.number(p.approved)],
  ['denied', (p, w) => w.number(p.denied)],
  ['procedural', (p, w) => w.number(p.denied_procedural)],
  ['approvalRate', (p, w) => w.rate(p.approval_rate)],
  ['medianDays', (p, w) => w.number(p.days_to_decide_median)],
  ['longestDays', (p, w) => w.number(p.days_to_decide_longest)],
  ['notices', (p, w) => w.number(p.notices_given)],
  ['noticeDays', (p, w) => w.number(p.days_to_notice_median)],
  ['renewalsDue', (p, w) => w.number(p.renewals.due)],
  ['renewed', (p, w) => w.number(p.renewals.renewed_in_time)],
  ['ended', (p, w) => w.number(p.renewals.ended_in_time)],
  ['renewalsLate', (p, w) => w.number(p.renewals.decided_late)],
  ['renewalsOpen', (p, w) => w.number(p.renewals.not_decided)],
  ['renewalRate', (p, w) => w.rate(p.renewals.in_time_rate)],
];

function CaseloadView({ report }: { report: Caseload }) {
  const words = useWords();
  const { t } = words;
  return (
    <>
      <p className="mb-4">{t('reports.caseload.units')}</p>
      <Table
        caption={t('reports.names.caseload')}
        headings={[
          t('reports.caseload.measure'),
          ...report.programs.map((p) => t(`reports.programs.${p.program}`)),
        ]}
        rows={CASELOAD.map(([key, value]) => (
          <tr key={key} className="border-b border-slate-200">
            <th scope="row" className={`${CELL} font-normal`}>
              {t(`reports.caseload.${key}`)}
            </th>
            {report.programs.map((p) => (
              <td key={p.program} className={CELL}>
                {value(p, words)}
              </td>
            ))}
          </tr>
        ))}
      />
    </>
  );
}

const KEPT = ['due', 'in_time', 'excused', 'late', 'not_done'] as const;
const COMPLETE = ['not_complete', 'asked_late'] as const;

/** One time limit: each program it applies to, and what there is to know about it. */
function Limit({ rows, report }: { rows: Measure[]; report: Compliance }) {
  const { t, number, rate, ours } = useWords();
  const first = rows[0] as Measure;
  const title = ours(`reports.compliance.measures.${first.measure}`, first.title);
  const fromComplete = rows.some((r) => r.not_complete !== null);
  const counts = [...KEPT, ...(fromComplete ? COMPLETE : [])];
  const said = [...new Set(rows.flatMap((r) => [r.blank, r.note]).filter((k) => k !== null))];
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-lg font-bold">{title}</h2>
      <p className="mb-2 text-sm" lang="en">
        {first.source}
      </p>
      <Table
        caption={t('reports.compliance.caption')}
        headings={[
          t('reports.compliance.program'),
          ...counts.map((key) => t(`reports.compliance.${key}`)),
          t('reports.compliance.rate'),
          t('reports.compliance.longest'),
        ]}
        rows={rows.map((row) => (
          <tr key={row.program} className="border-b border-slate-200">
            <th scope="row" className={`${CELL} font-normal`}>
              {t(`reports.programs.${row.program}`)}
            </th>
            {counts.map((key) => (
              <td key={key} className={CELL}>
                {row[key] === null ? t('reports.blank') : number(row[key])}
              </td>
            ))}
            <td className={CELL}>
              {row.blank || row.in_time === null ? t('reports.blank') : rate(row.in_time_rate)}
            </td>
            <td className={CELL}>
              {row.blank || row.late === null
                ? t('reports.blank')
                : row.longest_late_days === null
                  ? t('reports.compliance.noneLate')
                  : number(row.longest_late_days)}
            </td>
          </tr>
        ))}
      />
      {said.map((key) => (
        <p key={key} className="mt-2 text-sm">
          {ours(`reports.compliance.explanations.${key}`, report.explanations[key] ?? key)}
        </p>
      ))}
    </section>
  );
}

function ComplianceView({ report }: { report: Compliance }) {
  const { t } = useTranslation();
  const limits = [...new Set(report.measures.map((m) => m.measure))];
  return (
    <>
      <p className="mb-6">{t('reports.compliance.how')}</p>
      {limits.map((limit) => (
        <Limit
          key={limit}
          rows={report.measures.filter((m) => m.measure === limit)}
          report={report}
        />
      ))}
    </>
  );
}

function FormView({ name, report }: { name: ReportName; report: Form }) {
  const { t, number } = useWords();
  const said = (key: string | null) => key && (report.explanations[key] ?? key);
  return (
    <>
      <p className="mb-2">{t('reports.form.english')}</p>
      <p className="mb-4">
        {t('reports.form.source')}{' '}
        <a href={report.source} target="_blank" rel="noreferrer" lang="en" className="underline">
          {report.edition}
        </a>
      </p>
      <Table
        caption={t(`reports.names.${name}`)}
        headings={[
          t('reports.form.line'),
          t('reports.form.title'),
          t('reports.form.value'),
          t('reports.form.note'),
        ]}
        rows={report.figures.map((figure) => (
          <tr key={figure.line} className="border-b border-slate-200">
            <th scope="row" className={CELL}>
              {figure.line}
            </th>
            <td className={CELL} lang="en">
              {figure.title}
            </td>
            <td className={CELL}>
              {figure.value === null
                ? t('reports.blank')
                : typeof figure.value === 'number'
                  ? number(figure.value)
                  : figure.value}
            </td>
            <td className={`${CELL} text-sm`} lang="en">
              {said(figure.blank)} {said(figure.note)}
            </td>
          </tr>
        ))}
      />
    </>
  );
}

function View({ name, report }: { name: ReportName; report: Report }) {
  if (name === 'caseload') return <CaseloadView report={report as Caseload} />;
  if (name === 'compliance') return <ComplianceView report={report as Compliance} />;
  return <FormView name={name} report={report as Form} />;
}

/** Ask for the report to be counted (again), as of now. */
function Count({
  name,
  asked,
  queryKey,
  again,
  busy,
}: {
  name: ReportName;
  asked: Record<string, string>;
  queryKey: string[];
  again: boolean;
  busy: boolean;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [refused, setRefused] = useState(false);
  async function count() {
    setAsking(true);
    setRefused(false);
    try {
      await askReport(name, asked, user?.access_token as string);
      await client.invalidateQueries({ queryKey: privateKey(user?.profile.sub, queryKey) });
    } catch {
      setRefused(true);
    } finally {
      setAsking(false);
    }
  }
  return (
    <div className="mb-6">
      <Button onClick={() => void count()} busy={asking || busy}>
        {t(again ? 'reports.countAgain' : 'reports.count')}
      </Button>
      {refused && (
        <p role="alert" className="mt-2">
          {t('reports.countRefused')}
        </p>
      )}
    </div>
  );
}

function OneReport({ name }: { name: ReportName }) {
  const { t } = useTranslation();
  const { asked, form } = usePeriod(name);
  const queryKey = ['report', name, ...Object.values(asked)];
  const query = usePrivateQuery(
    queryKey,
    (token) => getReport<Report>(name, asked, token),
    // While it is being counted, look again now and then.
    { every: (found) => (found && (isAsked(found) || found.preparing) ? WAIT : false) },
  );
  const found: Report | Asked | null | undefined = query.data;
  const problem = (status: number) =>
    t(
      { 403: 'reports.noPermission', 422: `reports.refused.${REPORTS[name]}` }[status] ??
        'reports.error',
    );
  return (
    <>
      <p className="mb-2">
        <Link to="/reports" className="underline">
          {t('reports.all')}
        </Link>
      </p>
      <p className="mb-2">{t(`reports.about.${name}`)}</p>
      <p className="mb-6 font-semibold">{t('reports.warning')}</p>
      {form}
      <Count
        name={name}
        asked={asked}
        queryKey={queryKey}
        again={!!found && !isAsked(found)}
        busy={!!found && (isAsked(found) || found.preparing)}
      />
      <Loaded query={query} loading={t('reports.loading')} problem={problem}>
        {(report) =>
          report === null ? (
            <p>{t('reports.notCounted')}</p>
          ) : isAsked(report) ? (
            <p role="status" className="font-semibold">
              {t('reports.preparing')}
            </p>
          ) : (
            <>
              <About report={report} />
              <View name={name} report={report} />
            </>
          )
        }
      </Loaded>
    </>
  );
}

function Reports({ title, children }: { title: string; children: () => ReactNode }) {
  const { t } = useTranslation();
  return (
    <Page title={title}>
      <Guard
        signedOut={t('reports.signedOut')}
        permission="report:run"
        noPermission={t('reports.noPermission')}
      >
        {children}
      </Guard>
    </Page>
  );
}

export function ReportsPage() {
  const { t } = useTranslation();
  return (
    <Reports title={t('reports.title')}>
      {() => (
        <>
          <p className="mb-4">{t('reports.intro')}</p>
          <ul className="list-disc pl-6">
            {REPORT_NAMES.map((name) => (
              <li key={name} className="mb-3">
                <Link to={`/reports/${name}`} className="underline">
                  {t(`reports.names.${name}`)}
                </Link>
                <br />
                {t(`reports.about.${name}`)}
              </li>
            ))}
          </ul>
        </>
      )}
    </Reports>
  );
}

export function ReportPage() {
  const { t } = useTranslation();
  const { report = '' } = useParams();
  const name = REPORT_NAMES.find((n) => n === report);
  return (
    <Reports title={t(name ? `reports.names.${name}` : 'reports.title')}>
      {() =>
        name ? (
          <OneReport key={name} name={name} />
        ) : (
          <p>
            {t('reports.unknown')}{' '}
            <Link to="/reports" className="underline">
              {t('reports.all')}
            </Link>
          </p>
        )
      }
    </Reports>
  );
}
