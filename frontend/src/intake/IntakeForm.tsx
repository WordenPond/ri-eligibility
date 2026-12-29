import type { FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { FieldErrors } from '../components/fieldErrors';
import { stepsOf, type Step } from './draft';
import { validateAll, validateStep, type FieldError } from './errors';
import { AboutStep, CareStep, HouseholdStep } from './QuestionSteps';
import { ProgramsStep } from './ProgramsStep';
import { ReviewStep } from './ReviewStep';
import { SaveButton, SaveFailureAlert, SaveNote } from './SaveLater';
import {
  CostsStep,
  ExpensesStep,
  IncomeStep,
  LivingStep,
  PeopleStep,
  RelationshipsStep,
  RepresentativesStep,
  ResourcesStep,
  TransfersStep,
} from './steps';
import { useFocusRequest } from '../components/useFocusRequest';
import { useIntake, useOnline } from './useIntake';
import { useSigner } from './useSigner';

const HEADING = 'step-heading';
const SUMMARY = 'error-summary';

function ErrorSummary({ onFix }: { onFix: (error: FieldError) => void }) {
  const { t } = useTranslation();
  const { errors, failure } = useIntake();
  if (!errors.length && !failure) return null;

  const text = (e: FieldError) => {
    const row = e.row && t(`intake.rows.${e.row.section}`, { n: e.row.number });
    const place = [row, e.label && t(e.label)].filter(Boolean).join(', ');
    const message = t(`intake.errors.${e.code}`);
    return place ? `${place}: ${message}` : message;
  };

  return (
    <div
      id={SUMMARY}
      role="alert"
      tabIndex={-1}
      className="mb-6 rounded border-2 border-red-800 p-4"
    >
      <h3 className="mb-2 text-lg font-semibold">
        {t(failure ? `intake.failure.${failure}` : 'intake.errors.title')}
      </h3>
      <ul className="list-disc pl-6">
        {errors.map((e, i) => (
          <li key={i}>
            {e.id ? (
              <a
                href={`#${e.id}`}
                className="text-red-800 underline"
                onClick={(event) => {
                  event.preventDefault();
                  onFix(e);
                }}
              >
                {text(e)}
              </a>
            ) : (
              text(e)
            )}{' '}
            {e.detail && <span lang="en">{e.detail}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function IntakeForm() {
  const { t } = useTranslation();
  const { draft, ages, step, reviewed, errors, submitting, goTo, submit } = useIntake();
  const online = useOnline();
  const signer = useSigner().signer ?? 'applicant';
  const focus = useFocusRequest();
  const steps = stepsOf(draft);
  const index = steps.indexOf(step);

  function move(to: Step) {
    if (submitting) return;
    goTo(to);
    focus(HEADING);
  }

  /** Moves on to a step, or submits when there is none, once the answers are complete. */
  async function advance(to: Step | undefined) {
    // Reaching the review, and submitting, need every step to be complete: an answer changed
    // later (such as a person added) can undo an earlier one.
    const found =
      !to || to === 'review'
        ? validateAll(draft, ages, signer)
        : validateStep(draft, step, ages, signer);
    if (found.length) {
      goTo(step, found);
      focus(SUMMARY);
    } else if (to) {
      move(to);
    } else {
      await submit(signer);
      focus(SUMMARY);
    }
  }

  /** The words for this step: the applicant's own when they apply online, or their
   * representative's. */
  function intro(): string[] {
    const theirs = signer === 'representative' ? [`applyOnline.representative.steps.${step}`] : [];
    const own = online ? [...theirs, `applyOnline.steps.${step}`] : [];
    return draft.form === 'one'
      ? [...own, `apply.intro.${step}`, `intake.intro.${step}`]
      : [`intake.intro.${step}`];
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void advance(steps[index + 1]);
  }

  function fix(error: FieldError) {
    // Keep the errors, so the field still says what is wrong with it.
    if (error.step && error.id) {
      goTo(error.step, errors);
      focus(error.id);
    }
  }

  return (
    <form noValidate autoComplete="off" onSubmit={onSubmit}>
      <h2 id={HEADING} tabIndex={-1} className="mb-4 text-xl font-bold">
        {t('intake.stepOf', {
          n: index + 1,
          total: steps.length,
          title: t(`intake.steps.${step}`),
        })}
      </h2>
      <ErrorSummary onFix={fix} />
      <p className="mb-4">{t(intro())}</p>
      <FieldErrors.Provider
        value={errors.map((e) => ({ ...e, text: t(`intake.errors.${e.code}`) }))}
      >
        {step === 'people' && <PeopleStep focus={focus} />}
        {step === 'programs' && <ProgramsStep />}
        {step === 'relationships' && <RelationshipsStep focus={focus} />}
        {step === 'living' && <LivingStep />}
        {step === 'income' && <IncomeStep focus={focus} />}
        {step === 'expenses' && <ExpensesStep focus={focus} />}
        {step === 'resources' && <ResourcesStep focus={focus} />}
        {step === 'care' && <CareStep />}
        {step === 'transfers' && <TransfersStep focus={focus} />}
        {step === 'costs' && <CostsStep focus={focus} />}
        {step === 'representatives' && <RepresentativesStep focus={focus} />}
        {step === 'household' && <HouseholdStep />}
        {step === 'about' && <AboutStep />}
        {step === 'review' && <ReviewStep onChange={move} />}
      </FieldErrors.Provider>
      <div className="flex gap-4">
        {index > 0 && (
          <Button busy={submitting} onClick={() => move(steps[index - 1] as Step)}>
            {t('intake.back')}
          </Button>
        )}
        <Button primary type="submit" busy={submitting}>
          {t(step !== 'review' ? 'intake.next' : online ? 'applyOnline.submit' : 'intake.submit')}
        </Button>
        {reviewed && step !== 'review' && step !== 'about' && (
          <Button onClick={() => void advance('review')}>{t('intake.toReview')}</Button>
        )}
        <SaveButton />
      </div>
      <SaveFailureAlert />
      <p role="status" className="mt-4">
        {submitting ? t('intake.submitting') : <SaveNote />}
      </p>
    </form>
  );
}
