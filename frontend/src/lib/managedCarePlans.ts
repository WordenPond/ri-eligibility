/** Typed client for the managed care plans the State sends an 834 enrollment file to (#51):
 * public facts about each plan, with no case data. Anyone signed in may list them; only a policy
 * administrator (`policy:manage`) adds or changes one. docs/architecture/x12-834.md */
import { apiGet, apiPost, apiPut } from './api';

export interface PlanFields {
  name: string;
  /** The plan's federal employer identification number, as 99-9999999. */
  fein: string;
  /** Who the plan's files are addressed to (ISA08 and GS03). */
  trading_partner_id: string;
}

export interface Plan extends PlanFields {
  /** The State's plan number, which a person's managed care enrollment names. */
  plan_id: string;
}

const PLANS = '/v1/managed-care-plans';

export const listPlans = (token: string): Promise<{ plans: Plan[] }> =>
  apiGet(PLANS, undefined, token);

/** Refused with 409 when another plan has the number. */
export const createPlan = (body: Plan, token: string): Promise<Plan> => apiPost(PLANS, body, token);

export const changePlan = (planId: string, body: PlanFields, token: string): Promise<Plan> =>
  apiPut(`${PLANS}/${encodeURIComponent(planId)}`, body, token);
