/**
 * What the explanation shows of a trace: docs/architecture/snap-result-view.md. A trace is complete,
 * so it repeats itself: a rule lists every value it read, and the steps inside list them again.
 * Here each value is shown once, at the step that used it.
 */
import type { OpenFact, Outcome, TraceInput, TraceStep, Value } from '../lib/determinations';

/** How a step came out. An `established` step tests nothing: it works out a value. */
export type Status = Outcome | 'established' | 'beside' | 'left_out' | 'counted';

/** A name in the trace, such as `age[<person id>]` or `income[0]`, without its brackets. */
export interface Named {
  name: string;
  person: string | null;
}

export type Detail =
  | {
      kind: 'comparison';
      left: string;
      sign: string;
      right: string;
      as: 'money' | 'number' | 'date';
    }
  | { kind: 'missing'; names: Named[] }
  | { kind: 'note'; text: string };

export interface Step {
  label: string;
  person: string | null;
  /** The month it is about, its first day, when its label names one. */
  month: string | null;
  status: Status;
  reason: string | null;
  detail: Detail | null;
  values: TraceInput[];
  rule: TraceStep['rule'];
  figures: TraceStep['parameters'];
  steps: Step[];
  /** Whether it is on the way to what decided, when the result isn't a pass. */
  deciding: boolean;
}

// Steps that the rules show without letting them decide anything.
const ASIDE: Record<string, Status> = {
  'does not affect the decision': 'beside',
  'left out until it is verified': 'left_out',
  'counted before it is verified': 'counted',
};

// `person` is in the step's label and `household_facts` repeats the other values. The page shows
// the open facts and the household above the explanation, and `member_roles` names every member.
const HIDDEN = [
  'person',
  'household',
  'household_facts',
  'household_choices',
  'snap_household_members',
  'facts_needed',
  'facts_to_verify',
  'facts_without_effect',
  'not_given', // what was asked for and not given (#159): the notice lists it
  'late_on_day_30', // what was late on day 30 (#132): the notice lists it
  'late_after_period', // what was late at the end of a period renewed (#45): the notice lists it
];

/** Notes the SSI-method rules write in English, with people and amounts in them. The page shows them
 * as they are, marked as English; their names have words. */
export const ENGLISH_NOTES = ['income_explained', 'resources_explained'];

export function parseName(text: string): Named {
  const [, name = text, key = ''] = /^([^[]+)\[(.+)\]$/.exec(text) ?? [];
  // A number is a place in a list, and a month belongs to the step it is in.
  return { name, person: /^(\d*|\d{4}-\d\d)$/.test(key) ? null : key };
}

/** "Month 2027-05": the same step for each month, so the month is taken out of its label. */
const MONTH_LABEL = /^Month (\d{4}-\d\d)$/;

/** Takes "<person id>: something about them" apart. */
export function parseAbout(text: string): { person: string | null; text: string } {
  const [, person = null, rest = text] = /^([0-9a-f]{8}-[0-9a-f-]{27}): (.+)$/.exec(text) ?? [];
  return { person, text: rest };
}

function shows({ name, value }: TraceInput): boolean {
  if (value === null || HIDDEN.includes(name)) return false;
  if (name === 'household_notes') return (value as Value[]).length > 0;
  // An empty list is an answer ("none"). An empty object is a table with nothing in it.
  return typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length > 0;
}

// Steps that hold an answer the rules go by. They pass whatever it is, and their label is no question.
const ANSWERS = [
  'Another source has different information',
  'Disabled as SNAP defines it',
  'Energy assistance',
  'Heat or air conditioning',
  'Homeless',
  'Migrant or seasonal farm work',
  'Screening',
];

/** A step that asks for one yes or no. Its label is the question. */
function asks({ label, children, inputs, detail }: TraceStep): boolean {
  if (children.length || inputs.length !== 1 || ANSWERS.includes(label)) return false;
  return detail === 'missing input' || typeof inputs[0]?.value === 'boolean';
}

// The answers that the status already says. All others are shown: a "no" that passed (nothing was
// tested), a "yes" that failed (it isn't verified), and what still has to be verified.
const SAID: Partial<Record<Outcome, Value>> = { pass: true, fail: false, unknown: null };
const isSaid = ({ outcome, inputs }: TraceStep) => inputs[0]?.value === SAID[outcome];

function answerOf(step: TraceStep): TraceInput[] {
  if (isSaid(step)) return [];
  // A "yes" that the rules worked out from other facts doesn't say itself that one is unverified.
  const unproved = { verification: 'unverified', verify: true } as const;
  const isUnproved = (i: TraceInput) => step.outcome === 'fail' && !i.verification;
  return step.inputs.map((i) => ({ ...i, name: 'answer', ...(isUnproved(i) && unproved) }));
}

/** A rule holds its result in one inner step that says the same, so the two are shown as one. */
function merged(step: TraceStep): TraceStep {
  const [inner, another] = step.children;
  if (!step.rule || !inner || another || inner.rule || asks(inner)) return step;
  return {
    ...step,
    detail: inner.detail,
    reason_code: inner.reason_code,
    inputs: [...step.inputs, ...inner.inputs],
    children: inner.children,
  };
}

const COMPARISON = /^(\S+) [<>=!]+ (\S+)$/;
const ISO_DATE = /^\d{4}-\d\d-\d\d$/;

export function detailOf({ detail, inputs }: TraceStep): Detail | null {
  if (!detail || detail === 'missing input' || detail in ASIDE) return null;
  if (detail.startsWith('missing ')) {
    const names = detail.slice('missing '.length).split(', ');
    return { kind: 'missing', names: names.map(parseName) };
  }
  const [, left = '', right = ''] = COMPARISON.exec(detail) ?? [];
  const dates = ISO_DATE.test(left) && ISO_DATE.test(right);
  const difference = dates ? Date.parse(left) - Date.parse(right) : Number(left) - Number(right);
  if (!left || Number.isNaN(difference)) return { kind: 'note', text: detail };
  if (Number(right) === 0) return null; // "more than nothing": the value says it better
  // How the two really compare, so that a step that was not met doesn't show a false statement.
  const sign = difference < 0 ? '<' : difference > 0 ? '>' : '=';
  // Counts are numbers. Hours are decimal strings, as money is, and only their names tell them.
  const money = inputs.some((i) => typeof i.value === 'string' && !i.name.includes('hours'));
  return { kind: 'comparison', left, sign, right, as: dates ? 'date' : money ? 'money' : 'number' };
}

const keyOf = ({ name, value }: TraceInput) => `${name}=${JSON.stringify(value)}`;

function build(given: TraceStep, onTheWay: boolean): { step: Step; used: string[] } {
  const inner = merged(given);
  const { person, text } = parseAbout(inner.label);
  const [, month] = MONTH_LABEL.exec(text) ?? [];
  const label = month ? 'Month' : text;
  const detail = detailOf(inner);
  const children = inner.children.map((c) => build(c, onTheWay && c.outcome === inner.outcome));
  const steps = children.map((c) => c.step);
  const below = new Set(children.flatMap((c) => c.used));
  const own = new Map(inner.inputs.filter(shows).map((i) => [keyOf(i), i]));

  const tests =
    (asks(inner) && isSaid(inner)) ||
    COMPARISON.test(inner.detail ?? '') ||
    steps.some((s) => !['established', 'beside', 'left_out'].includes(s.status));
  const reached = inner.outcome === 'pass' && !tests ? 'established' : inner.outcome;

  return {
    used: [...below, ...own.keys()],
    step: {
      label,
      month: month ? `${month}-01` : null,
      person: person ?? (inner.inputs.find((i) => i.name === 'person')?.value as string) ?? null,
      status: ASIDE[inner.detail ?? ''] ?? reached,
      reason: inner.reason_code,
      detail,
      values: asks(inner)
        ? answerOf(inner)
        : [...own].filter(([k]) => !below.has(k)).map(([, i]) => i),
      rule: inner.rule,
      figures: inner.parameters,
      steps,
      // A step that only rests on something open elsewhere has nothing open of its own.
      deciding: onTheWay && (!steps.length || steps.some((s) => s.deciding)),
    },
  };
}

export const explain = (trace: TraceStep): Step => build(trace, trace.outcome !== 'pass').step;

const walk = (step: TraceStep): TraceStep[] => [step, ...step.children.flatMap(walk)];

/** The first step, from the top, that gave this reason. */
export const stepWithReason = (trace: TraceStep, reason: string): TraceStep | undefined =>
  walk(trace).find((s) => s.reason_code === reason);

/** What is on record about an open fact: what was reported, or the income or bill it is part of. */
export function onRecord(
  trace: TraceStep,
  { fact, fact_id }: Pick<OpenFact, 'fact' | 'fact_id'>,
): TraceInput | undefined {
  const known = walk(trace)
    .flatMap((s) => s.inputs)
    .filter((i) => fact_id !== null && i.fact_id === fact_id && i.value !== null);
  return (
    known.find((i) => parseName(i.name).name === fact) ??
    known.find((i) => typeof i.value === 'object' && !Array.isArray(i.value))
  );
}
