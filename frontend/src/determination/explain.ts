/**
 * What the explanation shows of a trace: docs/architecture/snap-result-view.md. A trace is complete,
 * so it repeats itself: a rule lists every value it read, and the steps inside list them again.
 * Here each value is shown once, at the step that used it.
 */
import type { OpenFact, Outcome, TraceInput, TraceStep, Value } from '../lib/determinations';
import { mayBeIncluded } from '../record/questions';

/** How a step came out. An `established` step tests nothing: it works out a value. */
export type Status = Outcome | 'established' | 'beside' | 'left_out';

/** A name in the trace, such as `age[<person id>]` or `income[0]`, without its brackets. */
export interface Named {
  name: string;
  person: string | null;
}

export type Detail =
  | { kind: 'comparison'; left: string; sign: string; right: string; money: boolean }
  | { kind: 'missing'; names: Named[] }
  | { kind: 'note'; text: string };

export interface Step {
  label: string;
  person: string | null;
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
};

// `person` is in the step's label and `household_facts` repeats the other values. The page shows
// the open facts and the household above the explanation, and `member_roles` names every member.
const HIDDEN = [
  'person',
  'household',
  'household_facts',
  'snap_household_members',
  'facts_needed',
  'facts_to_verify',
];

export function parseName(text: string): Named {
  const [, name = text, key = ''] = /^([^[]+)\[(.+)\]$/.exec(text) ?? [];
  return { name, person: /^\d*$/.test(key) ? null : key }; // a number is a place in a list
}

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

export function detailOf({ detail, inputs }: TraceStep): Detail | null {
  if (!detail || detail === 'missing input' || detail in ASIDE) return null;
  if (detail.startsWith('missing ')) {
    const names = detail.slice('missing '.length).split(', ');
    return { kind: 'missing', names: names.map(parseName) };
  }
  const [, left = '', right = ''] = COMPARISON.exec(detail) ?? [];
  const difference = Number(left) - Number(right);
  if (!left || Number.isNaN(difference)) return { kind: 'note', text: detail };
  if (Number(right) === 0) return null; // "more than nothing": the value says it better
  // How the two really compare, so that a step that was not met doesn't show a false statement.
  const sign = difference < 0 ? '<' : difference > 0 ? '>' : '=';
  const money = inputs.some((i) => typeof i.value === 'string'); // counts are numbers
  return { kind: 'comparison', left, sign, right, money };
}

const keyOf = ({ name, value }: TraceInput) => `${name}=${JSON.stringify(value)}`;

function build(given: TraceStep, onTheWay: boolean): { step: Step; used: string[] } {
  const inner = merged(given);
  const { person, text: label } = parseAbout(inner.label);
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

/**
 * The foster children and boarders that a decision left out because the household did not ask to
 * include them. It holds the same when nobody asked the household (#160).
 */
export function notIncluded(trace: TraceStep): string[] {
  const facts = walk(trace)
    .flatMap((s) => s.inputs)
    .find((i) => i.name === 'household_facts')?.value as
    | {
        people?: {
          id: string;
          arrangement: string | null;
          included_at_household_request: boolean;
        }[];
      }
    | undefined;
  return (facts?.people ?? [])
    .filter((p) => mayBeIncluded(p) && !p.included_at_household_request)
    .map((p) => p.id);
}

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
