/**
 * What was asked for to decide an EAD or LTSS application, and the day each thing came
 * (docs/architecture/complete-applications.md): the State's time to decide runs from the day the
 * last of them did. For workers who may record evidence. It decides nothing.
 */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { ConfirmButton } from '../components/ConfirmButton';
import { Loaded } from '../components/Loaded';
import { SelectField, TextField } from '../components/fields';
import { longDate } from '../lib/format';
import {
  getRequests,
  ITEMS,
  recordReceived,
  recordRequest,
  retractRequest,
  type InformationRequest,
  type InformationRequests,
  type Item,
} from '../lib/informationRequests';
import { useRecords, type Save, type Who } from './useRecords';

interface Recording {
  application: string;
  people: Who[];
  saving: boolean;
  save: Save<InformationRequests>;
}

/** One thing asked for, with what can still be said of it. */
function OnRecord({
  request,
  application,
  people,
  saving,
  save,
}: Recording & { request: InformationRequest }) {
  const { t, i18n } = useTranslation();
  const [received, setReceived] = useState('');
  const date = (iso: string) => longDate(iso, i18n.language);
  const item = t(`requests.item.${request.item}`);
  const who = people.find((p) => p.id === request.person_id)?.name;
  return (
    <li className="mb-4">
      <p>
        <strong>{item}</strong>
        {who && ` (${who})`}
        {': '}
        {request.received_on
          ? t('requests.came', { asked: date(request.asked_on), came: date(request.received_on) })
          : t('requests.waiting', { asked: date(request.asked_on) })}
      </p>
      {!request.received_on && (
        <div className="mt-2">
          <TextField
            id={`request-received-${request.id}`}
            type="date"
            label={t('requests.receivedOf', { item })}
            value={received}
            onChange={setReceived}
          />
          <Button
            busy={saving || !received}
            onClick={() =>
              void save((token) => recordReceived(application, request.id, received, token))
            }
          >
            {t('requests.receive')}
          </Button>
        </div>
      )}
      <div className="mt-2">
        <ConfirmButton
          busy={saving}
          onConfirm={() => save((token) => retractRequest(application, request.id, token))}
        >
          {t('requests.retract', { item })}
        </ConfirmButton>
      </div>
    </li>
  );
}

function RecordForm({ application, people, saving, save }: Recording) {
  const { t } = useTranslation();
  const [item, setItem] = useState('');
  const [who, setWho] = useState('');
  const [asked, setAsked] = useState('');
  const [received, setReceived] = useState('');
  const [missing, setMissing] = useState(false);

  function submit(event: FormEvent) {
    event.preventDefault();
    const incomplete = !item || !asked;
    setMissing(incomplete);
    if (incomplete || saving) return;
    const body = {
      item: item as Item,
      asked_on: asked,
      ...(received && { received_on: received }),
      ...(who && { person_id: who }),
    };
    void save(
      (token) => recordRequest(application, body, token),
      () => {
        setItem('');
        setWho('');
        setAsked('');
        setReceived('');
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('requests.add')}</h3>
      <SelectField
        id="request-item"
        label={t('requests.itemLabel')}
        value={item}
        onChange={setItem}
        options={ITEMS.map((value) => ({ value, label: t(`requests.item.${value}`) }))}
      />
      {people.length > 1 && (
        <SelectField
          id="request-person"
          label={t('requests.personLabel')}
          required={false}
          blank={t('requests.everyone')}
          value={who}
          onChange={setWho}
          options={people.map((p) => ({ value: p.id, label: p.name }))}
        />
      )}
      <TextField
        id="request-asked"
        type="date"
        label={t('requests.askedLabel')}
        value={asked}
        onChange={setAsked}
      />
      <TextField
        id="request-received"
        type="date"
        label={t('requests.receivedLabel')}
        hint={t('requests.receivedHint')}
        required={false}
        value={received}
        onChange={setReceived}
      />
      {missing && (
        <p role="alert" className="mb-4 font-semibold text-red-800">
          {t('requests.missing')}
        </p>
      )}
      <Button type="submit" busy={saving}>
        {t('requests.submit')}
      </Button>
    </form>
  );
}

export function RequestsPanel({ application, people }: { application: string; people: Who[] }) {
  const { t } = useTranslation();
  const { query, saving, problem, saved, save } = useRecords(
    ['information-requests', application],
    (token) => getRequests(application, token),
  );
  const recording = { application, people, saving, save };

  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t('requests.title')}</h2>
      <Loaded query={query} loading={t('requests.loading')} problem={() => t('requests.error')}>
        {({ requests }) => (
          <>
            <p className="mb-4">{t('requests.about')}</p>
            {requests.length === 0 ? (
              <p className="mb-4">{t('requests.none')}</p>
            ) : (
              <ul className="mb-4 list-disc pl-6">
                {requests.map((request) => (
                  <OnRecord key={request.id} request={request} {...recording} />
                ))}
              </ul>
            )}
            {problem && (
              <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
                {t([`requests.problem.${problem}`, 'requests.problem.error'])}
              </p>
            )}
            <p role="status" className="mb-4">
              {saved && t('requests.saved')}
            </p>
            <RecordForm {...recording} />
          </>
        )}
      </Loaded>
    </section>
  );
}
