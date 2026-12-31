/** The reports (ADR 0012, #332, #333): docs/architecture/reports.md. Totals only, counted by the
 * `reports` worker when asked for, and kept (#399). */
import { apiGet, apiPost } from './api';

export type ReportedProgram = 'snap' | 'magi' | 'ead' | 'ltss' | 'msp';

export interface Report {
  report: string;
  /** Days in Rhode Island, both included. */
  since: string;
  until: string;
  /** It counts what was recorded by then. */
  as_of: string;
  demo: boolean;
  demo_decisions_left_out: number;
  /** When the worker finished counting it. */
  counted_at: string | null;
  /** A newer count is being prepared. */
  preparing: boolean;
}

/** A report asked to be counted, which the worker hasn't counted yet (or couldn't). */
export interface Asked {
  id: string;
  report: string;
  since: string;
  until: string;
  as_of: string;
  asked_at: string;
  state: 'preparing' | 'counted' | 'refused';
  refused: string | null;
  run: string | null;
}

export const isAsked = (found: Report | Asked): found is Asked => 'state' in found;

export interface ProgramCaseload {
  program: ReportedProgram;
  unit: 'household' | 'individual';
  applications_filed: number;
  applications_waiting: number;
  decided: number;
  approved: number;
  denied: number;
  denied_procedural: number;
  approval_rate: number | null;
  days_to_decide_median: number | null;
  days_to_decide_longest: number | null;
  notices_given: number;
  days_to_notice_median: number | null;
  renewals: {
    due: number;
    renewed_in_time: number;
    ended_in_time: number;
    decided_late: number;
    not_decided: number;
    in_time_rate: number | null;
  };
}

export interface Caseload extends Report {
  programs: ProgramCaseload[];
}

/** How one time limit was kept, for one program. Null: it can't be measured, and never zero. */
export interface Measure {
  measure: string;
  title: string;
  program: ReportedProgram;
  source: string;
  parameters: string[];
  due: number | null;
  in_time: number | null;
  excused: number | null;
  late: number | null;
  not_done: number | null;
  in_time_rate: number | null;
  longest_late_days: number | null;
  /** Only for a limit that runs from a complete application; null for every other. */
  not_complete: number | null;
  asked_late: number | null;
  /** Keys of `explanations`: why it can't be measured, and what to know about it. */
  blank: string | null;
  note: string | null;
}

export interface Compliance extends Report {
  measures: Measure[];
  explanations: Record<string, string>;
}

export interface Figure {
  line: string;
  title: string;
  value: number | string | null;
  blank: string | null;
  note: string | null;
}

export interface Form extends Report {
  edition: string;
  source: string;
  version: number;
  figures: Figure[];
  explanations: Record<string, string>;
}

/** By days, by a calendar month, or by a quarter of a federal fiscal year. */
export const REPORTS = {
  caseload: 'days',
  compliance: 'days',
  'fns-366b': 'quarter',
  'performance-indicators': 'month',
  'eligibility-processing': 'month',
} as const;
export type ReportName = keyof typeof REPORTS;
export const REPORT_NAMES = Object.keys(REPORTS) as ReportName[];

/** The latest count of a report, what is being prepared when none is ready yet, or null when
 * nobody asked for it (`204`). */
export const getReport = async <R extends Report>(
  name: ReportName,
  period: Record<string, string>,
  token: string,
): Promise<R | Asked | null> =>
  (await apiGet<R | Asked | undefined>(
    `/v1/reports/${name}?${new URLSearchParams(period).toString()}`,
    undefined,
    token,
  )) ?? null;

/** Ask for a report to be counted again, as of now. */
export const askReport = (
  name: ReportName,
  period: Record<string, string>,
  token: string,
): Promise<Asked> =>
  apiPost(`/v1/reports/${name}?${new URLSearchParams(period).toString()}`, null, token);

const nth = (iso: string) => Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7)) - 1;

/** The calendar months that are over, latest first, as YYYY-MM. */
export const monthsOver = (today: string, many = 36): string[] =>
  Array.from({ length: many }, (_, i) => {
    const n = nth(today) - 1 - i;
    return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}`;
  });

/** The quarters that are over, latest first, as fiscal year and quarter ("2027-1"). A federal
 * fiscal year begins on October 1 of the year before. */
export const quartersOver = (today: string, many = 12): string[] =>
  Array.from({ length: many }, (_, i) => {
    const n = Math.floor((nth(today) + 3) / 3) - 1 - i;
    return `${Math.floor(n / 4)}-${(n % 4) + 1}`;
  });

/** The last 30 days, as the API counts them when it isn't told. */
export function lastDays(today: string): { since: string; until: string } {
  const day = new Date(`${today}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 29);
  return { since: day.toISOString().slice(0, 10), until: today };
}
