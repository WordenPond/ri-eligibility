import { describe, expect, it } from 'vitest';

import type { Outcome, TraceInput, TraceStep, Value } from '../lib/determinations';
import { ANA, input, rule, step } from '../test/decisions';
import { explain, onRecord, parseAbout, parseName, stepWithReason } from './explain';

const valuesOf = (trace: TraceStep) => explain(trace).values.map((v) => v.name);

describe('names in a trace', () => {
  it.each([
    ['net_income', { name: 'net_income', person: null }],
    [`age[${ANA}]`, { name: 'age', person: ANA }],
    ['income[0]', { name: 'income', person: null }],
  ])('%s', (text, named) => {
    expect(parseName(text)).toEqual(named);
  });

  it('takes the person out of a text about them, and leaves other colons alone', () => {
    expect(parseAbout(`${ANA}: does not take part`)).toEqual({
      person: ANA,
      text: 'does not take part',
    });
    expect(parseAbout('Not: fleeing')).toEqual({ person: null, text: 'Not: fleeing' });
  });
});

describe('what a step shows', () => {
  it('shows a rule and the one step that holds its result as one', () => {
    const shown = explain({
      ...rule('A rule', 'fail', { inputs: [input('read_by_the_rule', 5)] }),
      children: [
        step('A rule, worked out', 'fail', {
          detail: '5 <= 3',
          reason_code: 'SNAP-NET-OVER',
          inputs: [input('used_by_the_step', 3)],
          children: [step('A test', 'fail')],
        }),
      ],
    });
    expect(shown).toMatchObject({ label: 'A rule', reason: 'SNAP-NET-OVER' });
    expect(shown.values.map((v) => v.name)).toEqual(['read_by_the_rule', 'used_by_the_step']);
    expect(shown.detail).toMatchObject({ kind: 'comparison', sign: '>' });
    expect(shown.rule?.citation.source).toBe('7 CFR 273.10');
    expect(shown.steps.map((s) => s.label)).toEqual(['A test']);
  });

  it.each<[Outcome, Value, string | null]>([
    ['pass', true, null],
    ['pending_verification', false, null],
    ['unknown', null, 'missing input'],
  ])('keeps a question apart from its rule: %s, %j', (outcome, value, detail) => {
    const question = step('In school', outcome, { detail, inputs: [input('in_school', value)] });
    const shown = explain({ ...rule('A rule', outcome), children: [question] });
    expect(shown).toMatchObject({ label: 'A rule', values: [] });
    expect(shown.steps.map((s) => s.label)).toEqual(['In school']);
  });

  it.each([
    ['a rule inside it', [rule('Inner', 'pass')]],
    ['more than one step', [step('First', 'pass'), step('Second', 'pass')]],
    ['no steps', []],
  ])('keeps all steps of a rule with %s', (_, children) => {
    const shown = explain({ ...rule('Outer', 'pass'), children });
    expect(shown.steps.map((s) => s.label)).toEqual(children.map((c) => c.label));
  });

  it('shows each value once, at the lowest step that used it', () => {
    const used = [input('gross_income', '9000')];
    const trace = step('Totals', 'pass', {
      inputs: [...used, ...used, input('net_income', '1')],
      children: [step('Income', 'pass', { inputs: used })],
    });
    expect(valuesOf(trace)).toEqual(['net_income']);
    expect(explain(trace).steps[0]?.values).toEqual(used);
  });

  it('shows a value again where it changed', () => {
    const trace = step('After', 'pass', {
      inputs: [input('age', 36)],
      children: [step('Before', 'pass', { inputs: [input('age', 35)] })],
    });
    expect(valuesOf(trace)).toEqual(['age']);
  });

  it('leaves out what is not known, what is empty and what the page shows elsewhere', () => {
    const inputs = [
      input('ssn', null),
      input('members_until', {}),
      input('household_notes', []),
      input('household_facts', { everything: 'again' }),
      input('person', ANA),
      input('disqualifications', []),
    ];
    const shown = explain(step('A step', 'pass', { inputs }));
    expect(shown.person).toBe(ANA);
    expect(shown.values.map((v) => v.name)).toEqual(['disqualifications']); // "none" is an answer
  });

  it('says whom a step is about when only its label does', () => {
    const label = `${ANA}: disability, which changes nothing while they do not take part`;
    expect(explain(step(label, 'pass'))).toMatchObject({
      person: ANA,
      label: 'disability, which changes nothing while they do not take part',
    });
  });
});

describe('how a step came out', () => {
  const asked = (label: string, value: Value, outcome: Outcome, more: Partial<TraceInput> = {}) =>
    explain(step(label, outcome, { inputs: [input('recorded', value, more)] }));

  it.each<[Outcome, Value, string | null]>([
    ['pass', true, null],
    ['fail', false, null],
    ['unknown', null, 'missing input'],
  ])('lets %s speak for itself when the answer is %j', (outcome, value, detail) => {
    const shown = explain(
      step('Pregnant', outcome, { detail, inputs: [input('pregnant', value)] }),
    );
    expect(shown).toMatchObject({ status: outcome, values: [] });
  });

  it.each<[string, Partial<TraceStep>]>([
    ['another value', { inputs: [input('homeless', true), input('rent', '900')] }],
    ['steps of its own', { inputs: [input('homeless', true)], children: [step('Rent', 'pass')] }],
  ])('names the values of a step with %s', (_, more) => {
    const trace = step('Cost of housing', 'pass', more);
    expect(valuesOf(trace)).toEqual(trace.inputs.map((i) => i.name));
  });

  // Without this, the page would say that a condition is met for everyone who does not meet it.
  it('never says that a "no" is met', () => {
    const shown = asked('A step from a later version', false, 'pass', { verification: null });
    expect(shown.status).toBe('established');
    expect(shown.values).toMatchObject([{ name: 'answer', value: false, verification: null }]);
  });

  it.each([true, false])('shows an answer that has to be verified: %j', (value) => {
    const record = { verification: 'discrepant', verify: true } as const;
    const shown = asked('Physically or mentally unfit', value, 'pending_verification', record);
    expect(shown.status).toBe('pending_verification');
    expect(shown.values).toMatchObject([{ name: 'answer', value, ...record }]);
  });

  // Only a "yes" that is not verified can fail.
  it.each([
    ['recorded', 'pending', { verification: 'pending', verify: true }],
    ['worked out from other facts', 'unverified', { verification: null, verify: false }],
  ] as const)('says why a "yes" that was %s is not met', (_, verification, more) => {
    const shown = asked('Enough hours, or workfare, on record', true, 'fail', more);
    expect(shown.status).toBe('fail');
    const proof = { verification, verify: true };
    expect(shown.values).toMatchObject([{ name: 'answer', value: true, ...proof }]);
  });

  it.each([true, false])('names the value where the label is no question: %j', (value) => {
    const shown = asked('Energy assistance', value, 'pass');
    expect(shown.status).toBe('established');
    expect(shown.values).toMatchObject([{ name: 'recorded', value }]);
  });

  it('names what another source contradicts, whatever the answer is', () => {
    const record = { verification: 'discrepant', verify: true } as const;
    const shown = explain(
      step('Another source has different information', 'pending_verification', {
        inputs: [input('lives_together', true, record)],
      }),
    );
    expect(shown.status).toBe('pending_verification');
    expect(shown.values).toMatchObject([{ name: 'lives_together', value: true, ...record }]);
  });

  it('calls a step met only if it tested something', () => {
    const child = (outcome: 'pass' | 'unknown', detail: string | null) =>
      step('Inside', outcome, { detail, inputs: [input('size', 1), input('limit', 2)] });
    const around = (inner: TraceStep) => explain(step('Around', 'pass', { children: [inner] }));
    expect(around(child('pass', null)).status).toBe('established');
    expect(around(child('pass', '1 <= 2')).status).toBe('pass');
    expect(around(child('unknown', null)).status).toBe('pass');
    expect(around(child('pass', 'does not affect the decision')).status).toBe('established');
  });

  it.each([
    ['does not affect the decision', 'beside'],
    ['left out until it is verified', 'left_out'],
    ['counted before it is verified', 'counted'],
  ])('%s', (detail, status) => {
    expect(explain(step('Aside', 'pass', { detail }))).toMatchObject({ status, detail: null });
  });
});

describe('the detail of a step', () => {
  const detail = (text: string | null, value: Value = '1') =>
    explain(step('A step', 'pass', { detail: text, inputs: [input('x', value), input('y', 2)] }))
      .detail;

  it.each([
    ['9000 <= 2345', '>'],
    ['812.40 <= 3000', '<'],
    ['150 < 150.00', '='],
  ])('shows how the two sides of %s really compare', (text, sign) => {
    expect(detail(text)).toMatchObject({ kind: 'comparison', sign, as: 'money' });
  });

  it('knows counts from money', () => {
    expect(detail('2 < 3', 2)).toMatchObject({ left: '2', right: '3', as: 'number' });
  });

  it('knows hours from money, and compares days', () => {
    const hours = step('hours_of_engagement', 'fail', {
      detail: '20 >= 80',
      inputs: [input('hours[2027-05]', '20'), input('hours_needed[2027-05]', '80')],
    });
    expect(explain(hours).detail).toMatchObject({ sign: '<', as: 'number' });
    expect(detail('2027-08-01 <= 2027-07-05')).toMatchObject({ sign: '>', as: 'date' });
  });

  it('takes the month out of the label of a step, and out of its values', () => {
    const month = explain(step('Month 2027-05', 'fail'));
    expect(month).toMatchObject({ label: 'Month', month: '2027-05-01' });
    expect(explain(step('A step', 'pass')).month).toBeNull();
    expect(parseName('hours[2027-05]')).toEqual({ name: 'hours', person: null });
  });

  it('does not compare with nothing, which still was a test', () => {
    const shown = explain(
      step('Entitled', 'pass', { detail: '668 > 0', inputs: [input('amount', '668')] }),
    );
    expect(shown).toMatchObject({ detail: null, status: 'pass' });
  });

  it('lists what is missing, and for whom', () => {
    expect(detail(`missing income, age[${ANA}]`)).toEqual({
      kind: 'missing',
      names: [
        { name: 'income', person: null },
        { name: 'age', person: ANA },
      ],
    });
    expect(detail('missing input')).toBeNull();
    expect(detail(null)).toBeNull();
  });

  it.each(['rests on facts still missing', 'a < b'])('passes on any other remark: %s', (text) => {
    expect(detail(text)).toEqual({ kind: 'note', text });
  });
});

describe('the way to what decided', () => {
  const trace = (outcome: 'pass' | 'fail' | 'unknown') =>
    step('Root', outcome, {
      children: [
        step('Same outcome', outcome, { children: [step('Below', outcome)] }),
        step('Open elsewhere', outcome, { children: [step('Below', 'pending_verification')] }),
        step('Other outcome', 'pending_verification', { children: [step('Below', outcome)] }),
      ],
    });

  it.each(['fail', 'unknown'] as const)('follows %s down from the top', (outcome) => {
    const root = explain(trace(outcome));
    expect(root.deciding).toBe(true);
    expect(root.steps.map((s) => s.deciding)).toEqual([true, false, false]);
    expect(root.steps.flatMap((s) => s.steps).map((s) => s.deciding)).toEqual([true, false, false]);
  });

  it('has nothing to mark in an approval', () => {
    expect(JSON.stringify(explain(trace('pass')))).not.toContain('"deciding":true');
  });
});

describe('finding steps and evidence', () => {
  const record = { fact_id: 'evidence-1' };
  const bill = input('expense', { type: 'rent', amount: '900' }, record);
  const trace = step('Root', 'unknown', {
    children: [
      step('First', 'fail', { reason_code: 'SNAP-NET-OVER', inputs: [input('size', 1, record)] }),
      step('Second', 'fail', { reason_code: 'SNAP-NET-OVER', inputs: [bill] }),
      step('Third', 'pass', { inputs: [input('deductible_expenses', { medical: '35' })] }),
    ],
  });
  const open = (fact: string, fact_id: string | null) => ({ fact, fact_id, person: null });

  it('finds the first step that gave a reason', () => {
    expect(stepWithReason(trace, 'SNAP-NET-OVER')?.label).toBe('First');
    expect(stepWithReason(trace, 'SNAP-GROSS-OVER')).toBeUndefined();
  });

  it('finds what was reported, or the record that an open question is about', () => {
    expect(onRecord(trace, open('size', 'evidence-1'))?.value).toBe(1);
    expect(onRecord(trace, open('expense', 'evidence-1'))).toBe(bill);
    expect(onRecord(trace, open('medical_expense_is_for', 'evidence-1'))).toBe(bill);
    expect(onRecord(trace, open('expense', 'evidence-2'))).toBeUndefined();
    expect(onRecord(trace, open('ssn', null))).toBeUndefined();
  });
});
