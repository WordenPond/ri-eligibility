/**
 * The electronic checks and the proof of a Medicaid application (#43): ask a source about everyone
 * on it, record that documents prove what someone reported and, for MAGI, why income differs from
 * what was found. For workers who may record evidence. The API answers in counts and never says
 * what was found: that is read with the decision, which has to be made again.
 */
import { useId, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { MonthSelect } from '../components/MonthSelect';
import { SelectField } from '../components/fields';
import { FieldErrors } from '../components/fieldErrors';
import {
  answerStatus,
  CHECKS,
  EXPLANATIONS,
  PROOFS,
  recordExplanation,
  recordProof,
  runCheck,
  type Check,
  type Checked,
  type Proof,
  type StatusAnswer,
} from '../lib/medicaidChecks';
import type { MedicaidKind } from '../lib/ssiApplications';
import { statusErrors, type FormError } from '../ssi/draft';
import { emptyStatus, statusRequest } from '../ssi/status';
import { StatusFields } from '../ssi/StatusFields';
import { checkedWords } from './checkedWords';
import { Outcome } from './Outcome';
import type { Who } from './useRecords';
import { useSend } from './useSend';

interface Props {
  kind: MedicaidKind;
  application: string;
  /** Everyone on it: the income of someone not applying may count, too. */
  people: Who[];
  /** Those applying: nobody else is asked about their status (42 CFR 435.907(e)). */
  applying: Who[];
}

const asOptions = (people: Who[]) => people.map((p) => ({ value: p.id, label: p.name }));

function Ask({
  kind,
  application,
  applied,
  months,
}: Pick<Props, 'kind' | 'application'> & { applied: string; months: string[] }) {
  const { t } = useTranslation();
  const [month, setMonth] = useState('');
  const [done, setDone] = useState<{ check: Check; result: Checked } | null>(null);
  const { send, ...sending } = useSend();

  const said = done ? `${checkedWords(t, done.check, done.result)} ${t('checks.next')}` : '';

  return (
    <>
      <h3 className="mb-2 font-semibold">{t('checks.askTitle')}</h3>
      <p className="mb-4">{t('checks.askAbout')}</p>
      <MonthSelect
        id="check-month"
        label={t('checks.monthLabel')}
        hint={t('checks.monthHint')}
        applied={applied}
        months={months}
        value={month}
        onChange={setMonth}
      />
      <div className="mb-4 flex flex-wrap gap-4">
        {CHECKS[kind].map((check) => (
          <Button
            key={check}
            busy={sending.busy}
            onClick={() =>
              void send(
                (token) => runCheck(kind, application, check, month || null, token),
                (result) => setDone({ check, result }),
              )
            }
          >
            {t(`checks.ask.${kind === 'magi' && check === 'income' ? 'wages' : check}`)}
          </Button>
        ))}
      </div>
      <Outcome sending={sending} saved={said} />
    </>
  );
}

function ProofForm({ kind, application, people, applying }: Props) {
  const { t } = useTranslation();
  const [proof, setProof] = useState('');
  const [who, setWho] = useState('');
  const [missing, setMissing] = useState(false);
  const { send, ...sending } = useSend();

  function submit(event: FormEvent) {
    event.preventDefault();
    const incomplete = !proof || !who;
    setMissing(incomplete);
    if (incomplete || sending.busy) return;
    void send(
      (token) => recordProof(kind, application, proof as Proof, who, token),
      () => {
        setProof('');
        setWho('');
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('checks.proofTitle')}</h3>
      <p className="mb-4">{t('checks.proofAbout')}</p>
      <SelectField
        id="proof-what"
        label={t('checks.proofLabel')}
        value={proof}
        onChange={(value) => {
          setProof(value);
          if (value === 'status' && !applying.some((p) => p.id === who)) setWho('');
        }}
        options={PROOFS[kind].map((value) => ({ value, label: t(`checks.proof.${value}`) }))}
      />
      <SelectField
        id="proof-person"
        label={t('checks.proofPerson')}
        value={who}
        onChange={setWho}
        options={asOptions(proof === 'status' ? applying : people)}
      />
      {missing && <Missing />}
      <Button type="submit" busy={sending.busy}>
        {t('checks.proofSubmit')}
      </Button>
      <Outcome sending={sending} saved={t('checks.saved')} />
    </form>
  );
}

/** What someone applying says about their status after filing: an Extra Help lead comes without
 * one, and a permanent resident may not have known since when. */
function StatusForm({ kind, application, applying }: Omit<Props, 'people'>) {
  const { t } = useTranslation();
  const prefix = useId();
  const [who, setWho] = useState('');
  const [source, setSource] = useState('');
  const [said, setSaid] = useState(emptyStatus);
  const [errors, setErrors] = useState<FormError[]>([]);
  const { send, ...sending } = useSend();
  const id = (name: string) => `${prefix}-${name}`;

  function submit(event: FormEvent) {
    event.preventDefault();
    const found: FormError[] = [
      ...(who ? [] : [{ code: 'required' as const, id: id('person') }]),
      ...statusErrors(said, id),
      ...(source ? [] : [{ code: 'required' as const, id: id('source') }]),
    ];
    setErrors(found);
    if (found.length || sending.busy) return;
    const body = {
      ...statusRequest(said),
      person_id: who,
      source: source as StatusAnswer['source'],
    };
    void send(
      (token) => answerStatus(kind, application, body, token),
      () => {
        setWho('');
        setSource('');
        setSaid(emptyStatus());
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('checks.statusTitle')}</h3>
      <p className="mb-4">{t('checks.statusAbout')}</p>
      <FieldErrors.Provider
        value={errors.map((e) => ({ ...e, text: t(`intake.errors.${e.code}`) }))}
      >
        <SelectField
          id={id('person')}
          label={t('checks.statusPerson')}
          value={who}
          onChange={setWho}
          options={asOptions(applying)}
        />
        <StatusFields
          id={id}
          said={said}
          set={(change) => setSaid((now) => ({ ...now, ...change }))}
        />
        <SelectField
          id={id('source')}
          label={t('engagement.sourceLabel')}
          value={source}
          onChange={setSource}
          options={(['self_attested', 'caseworker'] as const).map((value) => ({
            value,
            label: t(`engagement.source.${value}`),
          }))}
        />
      </FieldErrors.Provider>
      {errors.length > 0 && (
        <p role="alert" className="mb-4 font-semibold text-red-800">
          {t('checks.statusMissing')}
        </p>
      )}
      <Button type="submit" busy={sending.busy}>
        {t('checks.statusSubmit')}
      </Button>
      <Outcome sending={sending} saved={t('checks.saved')} />
    </form>
  );
}

function ExplanationForm({ application, people }: Pick<Props, 'application' | 'people'>) {
  const { t } = useTranslation();
  const [why, setWhy] = useState('');
  const [who, setWho] = useState('');
  const [missing, setMissing] = useState(false);
  const { send, ...sending } = useSend();

  function submit(event: FormEvent) {
    event.preventDefault();
    const incomplete = !why || !who;
    setMissing(incomplete);
    if (incomplete || sending.busy) return;
    void send(
      (token) => recordExplanation(application, who, why, token),
      () => {
        setWhy('');
        setWho('');
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('checks.whyTitle')}</h3>
      <p className="mb-4">{t('checks.whyAbout')}</p>
      <SelectField
        id="explanation-why"
        label={t('checks.whyLabel')}
        value={why}
        onChange={setWhy}
        options={EXPLANATIONS.map((value) => ({
          value,
          label: t(`explain.explanations.${value}`),
        }))}
      />
      <SelectField
        id="explanation-person"
        label={t('checks.whyPerson')}
        value={who}
        onChange={setWho}
        options={asOptions(people)}
      />
      {missing && <Missing />}
      <Button type="submit" busy={sending.busy}>
        {t('checks.whySubmit')}
      </Button>
      <Outcome sending={sending} saved={t('checks.saved')} />
    </form>
  );
}

function Missing() {
  const { t } = useTranslation();
  return (
    <p role="alert" className="mb-4 font-semibold text-red-800">
      {t('checks.missing')}
    </p>
  );
}

export function ChecksPanel(props: Props & { applied: string; months: string[] }) {
  const { t } = useTranslation();
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t('checks.title')}</h2>
      <Ask {...props} />
      <ProofForm {...props} />
      <StatusForm {...props} />
      {props.kind === 'magi' && <ExplanationForm {...props} />}
    </section>
  );
}
