/** The managed care plans the State sends an 834 enrollment file to (#51): each plan's number,
 * name, federal employer identification number and trading partner ID. For policy administrators
 * only (`policy:manage`). None of it is about a person. docs/architecture/x12-834.md */
import { useState, type FormEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { FieldErrors, type FieldProblem } from '../components/fieldErrors';
import { TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { useFocusRequest } from '../components/useFocusRequest';
import { ApiError } from '../lib/api';
import {
  changePlan,
  createPlan,
  listPlans,
  type Plan,
  type PlanFields,
} from '../lib/managedCarePlans';

export const PLANS_PERMISSION = 'policy:manage';
const DONE = 'plans-done';

type Name = keyof Plan;
const FIELDS: readonly Name[] = ['plan_id', 'name', 'fein', 'trading_partner_id'];
/** What the API accepts, checked here first so that each field says plainly what is wrong. */
const RULES: Record<Name, RegExp> = {
  plan_id: /^[A-Za-z0-9]{1,12}$/,
  name: /^[A-Za-z0-9 .,&'()/-]{1,60}$/,
  fein: /^[0-9]{2}-[0-9]{7}$/,
  trading_partner_id: /^[A-Za-z0-9]{1,15}$/,
};
const LIMITS: Record<Name, number> = { plan_id: 12, name: 60, fein: 10, trading_partner_id: 15 };
const EMPTY: Plan = { plan_id: '', name: '', fein: '', trading_partner_id: '' };

const trimmed = (plan: Plan): Plan =>
  Object.fromEntries(FIELDS.map((f) => [f, plan[f].trim()])) as unknown as Plan;

/** The fields that break a rule, by the ids of their inputs. */
function wrong(plan: Plan, fields: readonly Name[], prefix: string, t: (k: string) => string) {
  return fields
    .filter((f) => !RULES[f].test(plan[f]))
    .map((f): FieldProblem => ({ id: `${prefix}-${f}`, text: t(`plans.errors.${f}`) }));
}

/** Why the API refused, said in words: by field when it names one. */
function refused(error: unknown, prefix: string, t: (k: string) => string): FieldProblem[] {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 409) return [{ id: `${prefix}-plan_id`, text: t('plans.errors.taken') }];
  if (status === 422 && error instanceof ApiError) {
    const named = error.issues
      .map((i) => i.loc[1])
      .filter((f): f is Name => FIELDS.includes(f as Name));
    if (named.length)
      return [...new Set(named)].map((f) => ({
        id: `${prefix}-${f}`,
        text: t(`plans.errors.${f}`),
      }));
  }
  const key =
    status === 404
      ? 'notFound'
      : status === 403
        ? 'noPermission'
        : status === 401
          ? 'signedOut'
          : 'failed';
  return [{ id: null, text: t(`plans.errors.${key}`) }];
}

function PlanForm({
  prefix,
  title,
  submit,
  start,
  fields,
  onSave,
  onCancel,
}: {
  prefix: string;
  title: string;
  submit: string;
  start: Plan;
  fields: readonly Name[];
  onSave: (plan: Plan) => Promise<void>;
  onCancel?: () => void;
}) {
  const { t } = useTranslation();
  const focus = useFocusRequest();
  const [plan, setPlan] = useState<Plan>(start);
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<FieldProblem[]>([]);
  const show = (found: FieldProblem[]) => {
    setProblems(found);
    focus(found[0]?.id ?? `${prefix}-problem`);
  };

  async function send(e: FormEvent) {
    e.preventDefault();
    const typed = trimmed(plan);
    const found = wrong(typed, fields, prefix, t);
    if (found.length) return show(found);
    setBusy(true);
    setProblems([]);
    try {
      await onSave(typed);
      setPlan(start);
    } catch (error) {
      show(refused(error, prefix, t));
    }
    setBusy(false);
  }

  const general = problems.find((p) => p.id === null);
  return (
    <form onSubmit={(e) => void send(e)} noValidate className="mt-8" aria-label={title}>
      <h2 className="mb-2 text-xl font-semibold">{title}</h2>
      {general && (
        <p
          id={`${prefix}-problem`}
          role="alert"
          tabIndex={-1}
          className="mb-4 font-semibold text-red-800"
        >
          {general.text}
        </p>
      )}
      <FieldErrors.Provider value={problems}>
        {fields.map((f) => (
          <TextField
            key={f}
            id={`${prefix}-${f}`}
            label={t(`plans.fields.${f}`)}
            hint={t(`plans.hints.${f}`)}
            value={plan[f]}
            onChange={(value) => setPlan({ ...plan, [f]: value })}
            maxLength={LIMITS[f]}
          />
        ))}
      </FieldErrors.Provider>
      <div className="flex flex-wrap gap-2">
        <Button primary type="submit" busy={busy}>
          {submit}
        </Button>
        {onCancel && <Button onClick={onCancel}>{t('plans.change.cancel')}</Button>}
      </div>
    </form>
  );
}

export function ManagedCarePlansPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('plans.title')}>
      <Guard
        signedOut={t('plans.signedOut')}
        permission={PLANS_PERMISSION}
        noPermission={t('plans.noPermission')}
      >
        {() => <Plans />}
      </Guard>
    </Page>
  );
}

/** Read inside the guard, so nothing is asked of the API before the permission is known. */
function Plans() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const token = user?.access_token as string;
  const focus = useFocusRequest();
  const query = usePrivateQuery(['managed-care-plans'], listPlans);
  const [done, setDone] = useState<ReactNode>(null);
  const [changing, setChanging] = useState<string | null>(null);
  const said = (text: string) => {
    setDone(text);
    focus(DONE);
    void query.refetch();
  };

  return (
    <>
      <p className="mb-4">{t('plans.intro')}</p>
      <p id={DONE} role="status" tabIndex={-1} className="mb-4">
        {done}
      </p>
      <Loaded
        query={query}
        loading={t('plans.loading')}
        problem={(status) => t(status === 403 ? 'plans.noPermission' : 'plans.error')}
      >
        {({ plans }) => {
          const chosen = plans.find((p) => p.plan_id === changing);
          return (
            <>
              {plans.length === 0 ? (
                <p>{t('plans.none')}</p>
              ) : (
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-slate-400">
                      {FIELDS.map((h) => (
                        <th key={h} scope="col" className="py-2 pr-4">
                          {t(`plans.fields.${h}`)}
                        </th>
                      ))}
                      <th scope="col" className="py-2 pr-4">
                        <span className="sr-only">{t('plans.change.column')}</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {plans.map((plan) => (
                      <tr key={plan.plan_id} className="border-b border-slate-200">
                        <th scope="row" className="py-2 pr-4 text-left font-mono font-normal">
                          {plan.plan_id}
                        </th>
                        <td className="py-2 pr-4">{plan.name}</td>
                        <td className="py-2 pr-4 font-mono">{plan.fein}</td>
                        <td className="py-2 pr-4 font-mono">{plan.trading_partner_id}</td>
                        <td className="py-2 pr-4">
                          <Button onClick={() => setChanging(plan.plan_id)}>
                            {t('plans.change.open', { plan: plan.plan_id })}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {chosen && (
                <PlanForm
                  key={chosen.plan_id}
                  prefix="plan-change"
                  title={t('plans.change.title', { plan: chosen.plan_id })}
                  submit={t('plans.change.submit')}
                  start={chosen}
                  fields={['name', 'fein', 'trading_partner_id']}
                  onCancel={() => setChanging(null)}
                  onSave={async ({ name, fein, trading_partner_id }: Plan) => {
                    const body: PlanFields = { name, fein, trading_partner_id };
                    await changePlan(chosen.plan_id, body, token);
                    setChanging(null);
                    said(t('plans.change.done', { plan: chosen.plan_id }));
                  }}
                />
              )}
            </>
          );
        }}
      </Loaded>
      <PlanForm
        prefix="plan-add"
        title={t('plans.add.title')}
        submit={t('plans.add.submit')}
        start={EMPTY}
        fields={FIELDS}
        onSave={async (plan) => {
          const added = await createPlan(plan, token);
          said(t('plans.add.done', { plan: added.plan_id }));
        }}
      />
    </>
  );
}
