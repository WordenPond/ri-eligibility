import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { emptyDraft, type FormKind } from './draft';
import { numberQuestion } from './medicaid';
import { QuestionFields } from './QuestionSteps';
import { FormContext, IntakeContext, type Intake } from './useIntake';

const MASKED = '•••-••-3456';

function field(ssn: string) {
  const draft = { ...emptyDraft('one'), about: { p1: { ssn } } };
  // Only the draft is read here.
  const intake = { one: { draft } } as unknown as Record<FormKind, Intake>;
  render(
    <IntakeContext.Provider value={intake}>
      <FormContext.Provider value="one">
        <QuestionFields
          questions={numberQuestion(draft, 'p1')}
          answers={{ ssn }}
          person="p1"
          onChange={() => undefined}
        />
      </FormContext.Provider>
    </IntakeContext.Provider>,
  );
  return screen.getByLabelText('Social Security number');
}

describe('a Social Security number shown masked', () => {
  it('says it is kept, and how to change it', () => {
    const input = field(MASKED);
    expect(input).toHaveValue(MASKED);
    expect(input).toHaveAccessibleDescription(
      'Kept as it was typed; only its last four digits are shown. Type all nine digits only to change it.',
    );
  });

  it('gives the usual hint for a number typed here', () => {
    expect(field('900-12-3456')).not.toHaveAccessibleDescription(/Kept as it was typed/);
  });
});
