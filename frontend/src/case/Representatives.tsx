/** Who acts for a person (#42): docs/architecture/authorized-representatives.md. Listed for anyone
 * who may read people; recorded and ended by a worker who may record evidence. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { ConfirmButton } from '../components/ConfirmButton';
import { CheckField, SelectField, TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { ApiError } from '../lib/api';
import { dayBefore, longDate } from '../lib/format';
import {
  endRepresentative,
  listRepresentatives,
  POWERS,
  powersOf,
  recordRepresentative,
  REPRESENTATIVE_BASES,
  type Representative,
  type RepresentativeIn,
  type RepresentativeProgram,
} from '../lib/representatives';
import { today } from '../intake/draft';

const SOURCES = ['document', 'self_attested', 'caseworker'] as const;
const BOXES = {
  medicaid: ['provider_or_staff', 'confidentiality_affirmed'],
  snap: ['agency_employee_or_retailer', 'written_approval', 'disqualified_for_fraud'],
} as const;
type Box =
  (typeof POWERS)[RepresentativeProgram][number] | (typeof BOXES)['medicaid' | 'snap'][number];

/** Why something could not be recorded: the key of the words that say so. */
function problemsOf(error: unknown): string[] {
  if (!(error instanceof ApiError)) return ['error'];
  if (error.status === 401) return ['signedOut'];
  if (error.status === 403) return ['forbidden'];
  if (error.status === 404) return ['notFound'];
  if (error.status !== 422) return ['error'];
  const known = [
    'confidentiality_not_affirmed',
    'written_approval_needed',
    'representative_disqualified',
    'future_date',
  ];
  const found = error.issues.map((i) => (known.includes(i.type) ? i.type : 'invalid'));
  return [...new Set(found)];
}

function Problems({ keys }: { keys: string[] }) {
  const { t } = useTranslation();
  if (keys.length === 0) return null;
  return (
    <div role="alert" className="mt-2 border-l-8 border-red-800 bg-red-50 p-4">
      {keys.map((key) => (
        <p key={key}>{t(`person.representatives.problem.${key}`)}</p>
      ))}
    </div>
  );
}

function RecordForm({ personId, onDone }: { personId: string; onDone: () => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [program, setProgram] = useState<RepresentativeProgram | ''>('');
  const [text, setText] = useState({ name: '', organization: '', signed_on: '', basis: '' });
  const [address, setAddress] = useState({ line1: '', city: '', state: '', zip5: '' });
  const [source, setSource] = useState('');
  const [boxes, setBoxes] = useState<Partial<Record<Box, boolean>>>({});
  const [saving, setSaving] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const id = (name: string) => `representative-${name}`;
  const label = (name: string) => t(`intake.fields.representatives.${name}`);
  const check = (name: Box) => (
    <CheckField
      key={name}
      id={id(name)}
      label={label(name)}
      checked={!!boxes[name]}
      onChange={(checked) => setBoxes({ ...boxes, [name]: checked })}
    />
  );

  async function save() {
    if (!program || !text.name.trim() || !text.basis || !text.signed_on || !source) {
      setProblems(['incomplete']);
      return;
    }
    const kept = [...POWERS[program], ...BOXES[program]];
    const line1 = address.line1.trim();
    const body = {
      program,
      name: text.name.trim(),
      ...(text.organization.trim() && { organization: text.organization.trim() }),
      ...(line1 && { address: { ...address, line1, state: address.state.trim().toUpperCase() } }),
      basis: text.basis,
      signed_on: text.signed_on,
      source,
      ...Object.fromEntries(kept.map((box) => [box, !!boxes[box]])),
    } as RepresentativeIn;
    setSaving(true);
    setProblems([]);
    try {
      await recordRepresentative(personId, body, user?.access_token as string);
      onDone();
    } catch (error) {
      setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <fieldset className="mt-4 rounded border border-slate-400 p-4">
      <legend className="px-1 text-lg font-semibold">{t('person.representatives.add')}</legend>
      <SelectField
        id={id('program')}
        label={label('program')}
        value={program}
        onChange={(value) => setProgram(value as RepresentativeProgram)}
        options={(['medicaid', 'snap'] as const).map((value) => ({
          value,
          label: t(`intake.representativePrograms.${value}`),
        }))}
      />
      {(['name', 'organization'] as const).map((name) => (
        <TextField
          key={name}
          id={id(name)}
          label={label(name)}
          value={text[name]}
          maxLength={200}
          required={name === 'name'}
          onChange={(value) => setText({ ...text, [name]: value })}
        />
      ))}
      <SelectField
        id={id('basis')}
        label={label('basis')}
        value={text.basis}
        onChange={(basis) => setText({ ...text, basis })}
        options={REPRESENTATIVE_BASES.map((value) => ({
          value,
          label: t(`intake.representativeBases.${value}`),
        }))}
      />
      <TextField
        id={id('signed_on')}
        type="date"
        label={label('signed_on')}
        value={text.signed_on}
        onChange={(signed_on) => setText({ ...text, signed_on })}
      />
      {program && (
        <fieldset className="mb-4">
          <legend className="mb-1 font-semibold">
            {t(`apply.representatives.powers.${program}`)}
          </legend>
          {POWERS[program].map(check)}
        </fieldset>
      )}
      {program === 'medicaid' && (
        <>
          {check('provider_or_staff')}
          {boxes.provider_or_staff && check('confidentiality_affirmed')}
        </>
      )}
      {program === 'snap' && (
        <>
          {check('agency_employee_or_retailer')}
          {boxes.agency_employee_or_retailer && check('written_approval')}
          {check('disqualified_for_fraud')}
        </>
      )}
      <fieldset className="mb-4">
        <legend className="mb-1 font-semibold">{t('apply.representatives.address')}</legend>
        {(['line1', 'city', 'state', 'zip5'] as const).map((name) => (
          <TextField
            key={name}
            id={id(name)}
            label={label(name)}
            value={address[name]}
            required={false}
            onChange={(value) => setAddress({ ...address, [name]: value })}
          />
        ))}
      </fieldset>
      <SelectField
        id={id('source')}
        label={t('person.representatives.source')}
        value={source}
        onChange={setSource}
        options={SOURCES.map((value) => ({
          value,
          label: t(`person.representatives.sources.${value}`),
        }))}
      />
      <Button primary busy={saving} onClick={() => void save()}>
        {t('person.representatives.save')}
      </Button>
      <Problems keys={problems} />
    </fieldset>
  );
}

function EndForm({
  personId,
  representative,
  onDone,
}: {
  personId: string;
  representative: Representative;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [on, setOn] = useState(today());
  const [saving, setSaving] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  async function end() {
    setSaving(true);
    setProblems([]);
    try {
      await endRepresentative(
        personId,
        representative.lineage_id,
        on,
        user?.access_token as string,
      );
      onDone();
    } catch (error) {
      setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="mt-2 flex flex-wrap items-end gap-3">
      <TextField
        id={`end-${representative.lineage_id}`}
        type="date"
        label={t('person.representatives.endedOn', { name: representative.name })}
        hint={t('person.representatives.endedOnHint')}
        value={on}
        onChange={setOn}
      />
      <ConfirmButton busy={saving} onConfirm={end}>
        {t('person.representatives.end')}
      </ConfirmButton>
      <Problems keys={problems} />
    </div>
  );
}

export function Representatives({ personId, canRecord }: { personId: string; canRecord: boolean }) {
  const { t, i18n } = useTranslation();
  const [adding, setAdding] = useState(false);
  const query = usePrivateQuery(['representatives', personId], (token) =>
    listRepresentatives(personId, token),
  );
  const date = (iso: string) => longDate(iso, i18n.language);
  const refresh = () => void query.refetch();
  return (
    <Loaded
      query={query}
      loading={t('person.representatives.loading')}
      problem={() => t('person.representatives.error')}
    >
      {({ representatives }) => (
        <>
          {representatives.length === 0 && <p>{t('person.representatives.none')}</p>}
          <ul className="list-disc pl-6">
            {representatives.map((r) => (
              <li key={r.lineage_id} className="mb-2">
                <p>
                  {t('person.representatives.line', {
                    name: [r.name, r.organization].filter(Boolean).join(', '),
                    program: t(`intake.representativePrograms.${r.program}`),
                    basis: t(`intake.representativeBases.${r.basis}`),
                  })}{' '}
                  {t(r.valid_to ? 'person.representatives.period' : 'person.representatives.open', {
                    from: date(r.valid_from),
                    to: r.valid_to ? date(dayBefore(r.valid_to)) : '',
                  })}
                </p>
                <p>
                  {powersOf(r)
                    .map((power) => t(`intake.fields.representatives.${power}`))
                    .join('; ')}
                </p>
                {canRecord && !r.valid_to && (
                  <EndForm personId={personId} representative={r} onDone={refresh} />
                )}
              </li>
            ))}
          </ul>
          {canRecord &&
            (adding ? (
              <RecordForm
                personId={personId}
                onDone={() => {
                  setAdding(false);
                  refresh();
                }}
              />
            ) : (
              <Button onClick={() => setAdding(true)}>{t('person.representatives.add')}</Button>
            ))}
        </>
      )}
    </Loaded>
  );
}
