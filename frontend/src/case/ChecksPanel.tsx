/**
 * The electronic checks and the proof of a Medicaid application (#43): ask a source about everyone
 * on it, record that documents prove what someone reported and, for MAGI, why income differs from
 * what was found. For workers who may record evidence. The API answers in counts and never says
 * what was found: that is read with the decision, which has to be made again.
 */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { MonthSelect } from '../components/MonthSelect';
import { SelectField } from '../components/fields';
import {
  CHECKS,
  EXPLANATIONS,
  PROOFS,
  recordExplanation,
  recordProof,
  runCheck,
  type Check,
  type Checked,
  type Proof,
} from '../lib/medicaidChecks';
import type { MedicaidKind } from '../lib/ssiApplications';
import { Outcome } from './Outcome';
import type { Who } from './useRecords';
import { useSend } from './useSend';

interface Props {
  kind: MedicaidKind;
  application: string;
  /** Everyone on it: the income of someone not applying may count, too. */
  people: Who[];
}

const asOptions = (people: Who[]) => people.map((p) => ({ value: p.id, label: p.name }));

function Ask({
  kind,
  application,
  applied,
  months,
}: Omit<Props, 'people'> & { applied: string; months: string[] }) {
  const { t } = useTranslation();
  const [month, setMonth] = useState('');
  const [done, setDone] = useState<{ check: Check; result: Checked } | null>(null);
  const { send, ...sending } = useSend();

  const said = () => {
    if (!done) return '';
    const { check, result } = done;
    const parts = [t('checks.asked', { check: t(`checks.source.${check}`), count: result.asked })];
    if (result.found !== undefined) parts.push(t('checks.found', { count: result.found }));
    if (result.confirmed !== undefined)
      parts.push(t('checks.confirmed', { count: result.confirmed }));
    if (result.without_ssn) parts.push(t('checks.withoutSsn', { count: result.without_ssn }));
    return [...parts, t('checks.next')].join(' ');
  };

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
      <Outcome sending={sending} saved={said()} />
    </>
  );
}

function ProofForm({ kind, application, people }: Props) {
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
        onChange={setProof}
        options={PROOFS[kind].map((value) => ({ value, label: t(`checks.proof.${value}`) }))}
      />
      <SelectField
        id="proof-person"
        label={t('checks.proofPerson')}
        value={who}
        onChange={setWho}
        options={asOptions(people)}
      />
      {missing && <Missing />}
      <Button type="submit" busy={sending.busy}>
        {t('checks.proofSubmit')}
      </Button>
      <Outcome sending={sending} saved={t('checks.saved')} />
    </form>
  );
}

function ExplanationForm({ application, people }: Omit<Props, 'kind'>) {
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
      {props.kind === 'magi' && <ExplanationForm {...props} />}
    </section>
  );
}
