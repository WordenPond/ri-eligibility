import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { Loaded } from '../components/Loaded';
import {
  denyForMissedInterview,
  denyForMissingProof,
  type Determination,
} from '../lib/determinations';
import { longDate } from '../lib/format';
import { getSnapClock, type ClockFact, type SnapClock } from '../lib/snapApplications';
import { problemOf } from './problem';
import type { Words } from './useWords';

/** What the household owes, by person, then what the whole household owes. */
function Facts({ facts, words }: { facts: ClockFact[]; words: Words }) {
  const { t } = useTranslation();
  const about = [...new Set(facts.map((f) => f.person))];
  return (
    <ul className="list-disc pl-6">
      {about.map((person) => (
        <li key={person ?? 'household'}>
          <strong>{person ? words.person(person) : t('result.wholeHousehold')}</strong>
          {': '}
          {[
            ...new Set(facts.filter((f) => f.person === person).map((f) => words.fact(f.fact))),
          ].join(', ')}
        </li>
      ))}
    </ul>
  );
}

/** A worker confirms that the household caused the delay, once the clock allows it: for proof it
 * did not give (`deny`), or for the interview it missed (`denyInterview`). */
function Deny({
  today,
  from,
  kind,
  act,
}: {
  today: string;
  from: string;
  kind: 'deny' | 'denyInterview';
  act: (token: string) => Promise<Determination>;
}) {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [checked, setChecked] = useState(false);
  const [denying, setDenying] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const open = useRef(false);
  useEffect(() => {
    open.current = true;
    return () => {
      open.current = false;
    };
  }, []);

  const confirm = `confirm-${kind}`;
  if (today < from)
    return (
      <p className="mb-4">{t(`clock.${kind}.notYet`, { date: longDate(from, i18n.language) })}</p>
    );

  async function deny() {
    if (!checked) {
      setProblem('confirm');
      document.getElementById(confirm)?.focus();
      return;
    }
    setDenying(true);
    setProblem(null);
    try {
      const made = await act(user?.access_token as string);
      if (open.current) await navigate(`/determinations/${made.determination_id}`);
    } catch (error) {
      setProblem(problemOf(error));
      setDenying(false);
    }
  }

  return (
    <div className="mb-4 border-l-8 border-slate-500 bg-slate-50 p-4">
      <h3 className="mb-2 text-lg font-bold">{t(`clock.${kind}.title`)}</h3>
      <p className="mb-2">{t(`clock.${kind}.what`)}</p>
      <div className="mb-4 flex items-start gap-3">
        <input
          id={confirm}
          type="checkbox"
          className="mt-1 size-5 shrink-0"
          checked={checked}
          onChange={(e) => setChecked(e.target.checked)}
          aria-invalid={problem === 'confirm'}
        />
        <label htmlFor={confirm}>{t(`clock.${kind}.confirm`)}</label>
      </div>
      {problem && (
        <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
          {t([`clock.problem.${problem}`, `decide.problem.${problem}`, 'decide.problem.refused'])}
        </p>
      )}
      <Button busy={denying} onClick={() => void deny()}>
        {t(denying ? 'clock.deny.submitting' : `clock.${kind}.submit`)}
      </Button>
    </div>
  );
}

/** The interview the household missed (#45): whether it was told and got in touch since, and the
 * denial for it once that is the household's delay (7 CFR 273.2(e)(3), (g)(3)). */
function Missed({ clock }: { clock: SnapClock }) {
  const { t, i18n } = useTranslation();
  const missed = clock.missed_interview;
  if (clock.decided || !missed) return null;
  const date = (iso: string) => longDate(iso, i18n.language);
  const id = clock.application_id;
  return (
    <div className="mb-4">
      <h3 className="mb-2 text-lg font-bold">{t('clock.interview.title')}</h3>
      <p className="mb-2">{t('clock.interview.missed', { date: date(missed.missed_on) })}</p>
      {missed.notice_given_on ? (
        <p className="mb-2">
          {t('clock.interview.told', {
            date: date(missed.notice_given_on),
            due: missed.due_on ? date(missed.due_on) : '',
          })}
        </p>
      ) : (
        <p className="mb-2">
          {t('clock.interview.notTold')}{' '}
          <Link className="underline" to={`/snap/applications/${id}/missed-interview-notice`}>
            {t('clock.interview.notice')}
          </Link>
        </p>
      )}
      {missed.contacted_on && (
        <p className="mb-2">
          {t('clock.interview.contacted', { date: date(missed.contacted_on) })}
        </p>
      )}
      {missed.may_deny_from && (
        <Deny
          today={clock.today}
          from={missed.may_deny_from}
          kind="denyInterview"
          act={(token) => denyForMissedInterview(id, token)}
        />
      )}
    </div>
  );
}

function Shown({ clock, words }: { clock: SnapClock; words: Words }) {
  const { t, i18n } = useTranslation();
  const date = (iso: string) => longDate(iso, i18n.language);
  const late = !clock.decided && clock.today > clock.decide_by;
  return (
    <>
      <dl className="mb-4">
        <dt className="font-semibold">{t('clock.waited')}</dt>
        <dd className="mb-2">
          {t('clock.days', { count: clock.days_since_filing, today: date(clock.today) })}
        </dd>
        <dt className="font-semibold">{t('clock.decideBy')}</dt>
        <dd className="mb-2">
          {date(clock.decide_by)}
          {late && <strong className="ml-2 text-red-800">{t('clock.past')}</strong>}
        </dd>
        <dt className="font-semibold">{t('clock.denyAfter')}</dt>
        <dd className="mb-2">{date(clock.deny_after)}</dd>
        {!clock.decided && clock.waiting_on && (
          <>
            <dt className="font-semibold">{t('clock.waitingOn.title')}</dt>
            <dd className="mb-2">
              {t(
                clock.waiting_on === 'household' && clock.still_missing.length === 0
                  ? 'clock.waitingOn.householdInterview'
                  : `clock.waitingOn.${clock.waiting_on}`,
              )}
            </dd>
          </>
        )}
      </dl>
      {clock.decided && <p className="mb-4">{t('clock.decided')}</p>}
      {clock.asked.length > 0 && (
        <>
          <h3 className="mb-2 text-lg font-bold">{t('clock.asked.title')}</h3>
          <ul className="mb-4">
            {clock.asked.map((a) => (
              <li key={a.determination_id} className="mb-2">
                {t('clock.asked.when', { given: date(a.given_on), due: date(a.due_on) })}
                <Facts facts={a.facts} words={words} />
              </li>
            ))}
          </ul>
        </>
      )}
      {!clock.decided && clock.still_missing.length > 0 && (
        <>
          <h3 className="mb-2 text-lg font-bold">{t('clock.missing')}</h3>
          <div className="mb-4">
            <Facts facts={clock.still_missing} words={words} />
          </div>
        </>
      )}
      <Missed clock={clock} />
      {!clock.decided && clock.waiting_on === 'household' && clock.may_deny_from && (
        <Deny
          today={clock.today}
          from={clock.may_deny_from}
          kind="deny"
          act={(token) => denyForMissingProof(clock.application_id, token)}
        />
      )}
    </>
  );
}

/** How long the application has waited, and on whom (#159). */
export function Clock({ applicationId, words }: { applicationId: string; words: Words }) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['clock', applicationId], (token) =>
    getSnapClock(applicationId, token),
  );
  return (
    <section aria-labelledby="clock-title" className="mb-6">
      <h2 id="clock-title" className="mb-2 text-xl font-bold">
        {t('clock.title')}
      </h2>
      <Loaded
        query={query}
        loading={t('clock.loading')}
        problem={(status, type) =>
          t(status === 409 && type ? [`decide.problem.${type}`, 'clock.error'] : 'clock.error')
        }
      >
        {(clock) => <Shown clock={clock} words={words} />}
      </Loaded>
    </section>
  );
}
