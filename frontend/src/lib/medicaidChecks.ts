/** Typed client for the electronic checks and the proof a worker records on a Medicaid application
 * (#43; docs/architecture/msp-application.md, magi-application.md), and for community engagement
 * (#46; community-engagement.md). None of them decides anything. */
import { apiPost } from './api';
import { PROGRAMS, type MedicaidKind, type StatusSaid } from './ssiApplications';

export type Check = 'income' | 'asset' | 'status';
export type Proof = 'income' | 'resource' | 'status';

/** MAGI has no resource test. */
export const CHECKS: Record<MedicaidKind, Check[]> = {
  msp: ['income', 'asset', 'status'],
  ead: ['income', 'asset', 'status'],
  ltss: ['income', 'asset', 'status'],
  magi: ['income', 'status'],
};
export const PROOFS: Record<MedicaidKind, Proof[]> = {
  msp: ['income', 'resource', 'status'],
  ead: ['income', 'resource', 'status'],
  ltss: ['income', 'resource', 'status'],
  magi: ['income', 'status'],
};

/** Counts only: what was found is evidence, read with the decision. */
export interface Checked {
  asked: number;
  without_ssn: number;
  /** MAGI's income check: how many had a record. */
  found?: number;
  /** The status check: how many were confirmed. */
  confirmed?: number;
}

const path = (kind: MedicaidKind, id: string, what: string) =>
  `${PROGRAMS[kind].api}/${encodeURIComponent(id)}/${what}`;

/** `month`: the first day of the month it is for; null is the month of application. A check for
 * the month that renews a period begins the renewal (#365). */
export const runCheck = (
  kind: MedicaidKind,
  id: string,
  check: Check,
  month: string | null,
  token: string,
): Promise<Checked> => apiPost(path(kind, id, `${check}-check`), month ? { month } : {}, token);

export const recordProof = (
  kind: MedicaidKind,
  id: string,
  proof: Proof,
  person_id: string,
  token: string,
): Promise<void> => apiPost(path(kind, id, `${proof}-proof`), { person_id }, token);

/** What someone applying says about their status after filing, or a worker found. It never writes
 * over a status that is already proved. */
export interface StatusAnswer extends StatusSaid {
  person_id: string;
  source: 'self_attested' | 'caseworker';
}

export const answerStatus = (
  kind: MedicaidKind,
  id: string,
  body: StatusAnswer,
  token: string,
): Promise<void> => apiPost(path(kind, id, 'status-answer'), body, token);

/** The explanations Rhode Island accepts for a difference in income (210-RICR-30-00-5 §5.10(B)). */
export const EXPLANATIONS = [
  'lost_job',
  'decrease_in_hours',
  'multiple_employers',
  'self_employed',
  'do_not_file_taxes',
  'have_not_filed_taxes_yet',
  'homeless',
  'domestic_violence',
  'natural_disaster',
  'fluctuating_income',
  'commissions',
  'capital_gains',
  'dividends',
  'royalties',
  'seasonal_worker',
  'divorce_or_marriage',
  'death_in_family',
  'identity_theft',
] as const;

export const recordExplanation = (
  id: string,
  person_id: string,
  explanation: string,
  token: string,
): Promise<void> =>
  apiPost(path('magi', id, 'income-explanation'), { person_id, explanation }, token);

export const SOURCES = ['self_attested', 'document', 'caseworker'] as const;
export const EDUCATION = ['not_enrolled', 'less_than_half_time', 'half_time', 'full_time'] as const;
/** Without high unemployment, which Rhode Island doesn't offer (community-engagement.md). */
export const HARDSHIPS = ['inpatient', 'disaster', 'medical_travel'] as const;
export const EXCLUSIONS = [
  'former_foster_youth',
  'caregiver',
  'disabled_veteran',
  'medically_frail',
  'tanf_compliant',
  'treatment_program',
  'postpartum',
  'seasonal_worker',
] as const;
export type ExclusionQuestion = (typeof EXCLUSIONS)[number];

/** A month as a whole: one said again replaces the one on record. Left out: not asked. */
export interface EngagementMonth {
  month: string;
  work_hours?: string;
  community_service_hours?: string;
  work_program_hours?: string;
  education?: string;
  credit_hours?: string;
  class_hours?: string;
  hardship?: string[];
}

export interface EngagementAnswer {
  person_id: string;
  source: string;
  months?: EngagementMonth[];
  /** Laid over the answers on record: one left out stays as it was. */
  exclusions?: Partial<Record<ExclusionQuestion, boolean>>;
}

export const recordEngagement = (
  id: string,
  body: EngagementAnswer,
  token: string,
): Promise<void> => apiPost(path('magi', id, 'community-engagement'), body, token);

/** From a year before the application, which a renewal can look back on, through this month,
 * latest first, as YYYY-MM-DD. */
export function engagementMonths(applied: string, today: string): string[] {
  const nth = (iso: string) => Number(iso.slice(0, 4)) * 12 + Number(iso.slice(5, 7)) - 1;
  const last = nth(today);
  const first = Math.min(nth(applied), last) - 12;
  return Array.from({ length: last - first + 1 }, (_, i) => {
    const n = last - i;
    return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}-01`;
  });
}

/** Hours someone can answer with for a month, those of school only if less than half time. */
export const HOURS = ['work_hours', 'community_service_hours', 'work_program_hours'] as const;
export const SCHOOL_HOURS = ['credit_hours', 'class_hours'] as const;
export const ENGAGEMENT_HOURS = [...HOURS, ...SCHOOL_HOURS] as const;
