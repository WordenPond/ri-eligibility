/**
 * An application being entered for a program counted by the SSI method (#48): a Medicare Savings
 * Program (docs/architecture/msp-application.md) or Medicaid for elders and adults with
 * disabilities (ead-application.md). Held in the page's memory only, never written anywhere.
 *
 * The two share the people, income and resources. MSP adds each person's Medicare and the
 * applicant's Extra Help; EAD adds who found each person blind or disabled.
 *
 * Every field's id is the place of its answer in the request (`people-0-medicare-part_a`), so an
 * error the API returns at `["body", "people", 0, "medicare", "part_a"]` is shown at that field.
 */
import type { ApiIssue } from '../lib/api';
import type {
  FindingSource,
  SsiApplicationRequest,
  SsiKind,
  SsiPersonRequest,
} from '../lib/ssiApplications';
import { parseHours, parseMoney, today, type YesNo } from '../intake/draft';

export type { YesNo };

export type PartA = '' | 'premium_free' | 'bought' | 'none';
/** Who receives an income, or owns a resource. */
export type Who = 'applicant' | 'spouse';

export interface PersonDraft {
  given_name: string;
  family_name: string;
  birth_date: string;
  citizenship_status: string;
  disabled: YesNo;
  /** These may be left open: the decision asks for them then. */
  part_a: PartA;
  part_b: YesNo;
  part_b_immunosuppressive_only: YesNo;
  may_buy_part_a_after_work: YesNo;
  /** EAD: who found the person disabled, or blind; empty for nobody. */
  disabled_by: FindingSource | '';
  blind_by: FindingSource | '';
}

export interface IncomeDraft {
  key: string;
  person: Who | '';
  type: string;
  amount: string;
  frequency: string;
  hours_per_week: string;
  business_expenses: string;
}

export interface ResourceDraft {
  key: string;
  owner: Who | 'both' | '';
  type: string;
  value: string;
}

export interface SsiDraft {
  kind: SsiKind;
  application_date: string;
  applicant: PersonDraft;
  /** Whether the applicant lives with a spouse. */
  has_spouse: YesNo;
  spouse: PersonDraft;
  spouse_applying: YesNo;
  income: IncomeDraft[];
  resources: ResourceDraft[];
  extra_help: YesNo;
  extra_help_filed_on: string;
  /** May be left open. */
  objected: YesNo;
  submission_key: string;
}

const person = (): PersonDraft => ({
  given_name: '',
  family_name: '',
  birth_date: '',
  citizenship_status: '',
  disabled: '',
  part_a: '',
  part_b: '',
  part_b_immunosuppressive_only: '',
  may_buy_part_a_after_work: '',
  disabled_by: '',
  blind_by: '',
});

export const emptyDraft = (
  kind: SsiKind,
  submissionKey: string = crypto.randomUUID(),
): SsiDraft => ({
  kind,
  application_date: today(),
  applicant: person(),
  has_spouse: '',
  spouse: person(),
  spouse_applying: '',
  income: [],
  resources: [],
  extra_help: '',
  extra_help_filed_on: '',
  objected: '',
  submission_key: submissionKey,
});

export const newIncome = (): IncomeDraft => ({
  key: crypto.randomUUID(),
  person: '',
  type: '',
  amount: '',
  frequency: '',
  hours_per_week: '',
  business_expenses: '',
});

export const newResource = (): ResourceDraft => ({
  key: crypto.randomUUID(),
  owner: '',
  type: '',
  value: '',
});

/** The people on the application, in the order of the request: the applicant, then a spouse. */
export const people = (draft: SsiDraft): Who[] =>
  draft.has_spouse === 'yes' ? ['applicant', 'spouse'] : ['applicant'];

export const personId = (who: Who, name: string) => `people-${who === 'applicant' ? 0 : 1}-${name}`;
export const medicareId = (who: Who, name: string) => personId(who, `medicare-${name}`);
export const findingId = (who: Who, type: 'disabled' | 'blind') =>
  personId(who, `findings-${type}`);

// -- checks before sending ----------------------------------------------------------------------

export type ErrorCode = 'required' | 'date' | 'futureDate' | 'amount' | 'hours' | 'server';

export interface FormError {
  code: ErrorCode;
  /** The field to fix; null when the API didn't say. */
  id: string | null;
  /** The API's own (English) message. */
  detail?: string;
}

const isDate = (text: string) =>
  /^\d{4}-\d\d-\d\d$/.test(text) && !Number.isNaN(Date.parse(`${text}T00:00:00Z`));

function dateError(id: string, text: string, required = true): FormError[] {
  if (!text) return required ? [{ code: 'required', id }] : [];
  if (!isDate(text)) return [{ code: 'date', id }];
  return text > today() ? [{ code: 'futureDate', id }] : [];
}

const required = (id: string, answer: string): FormError[] =>
  answer ? [] : [{ code: 'required', id }];

function personErrors(draft: SsiDraft, who: Who): FormError[] {
  const p = draft[who];
  const id = (name: string) => personId(who, name);
  return [
    ...required(id('given_name'), p.given_name.trim()),
    ...required(id('family_name'), p.family_name.trim()),
    ...dateError(id('birth_date'), p.birth_date),
    ...required(id('citizenship_status'), p.citizenship_status),
    ...required(id('disabled'), p.disabled),
  ];
}

function moneyError(id: string, text: string, needed = true): FormError[] {
  if (!text.trim()) return needed ? [{ code: 'required', id }] : [];
  return parseMoney(text) === null ? [{ code: 'amount', id }] : [];
}

/** What has to be fixed before the application can be sent. */
export function validate(draft: SsiDraft): FormError[] {
  const who = people(draft);
  return [
    ...dateError('application_date', draft.application_date),
    ...personErrors(draft, 'applicant'),
    ...required('has_spouse', draft.has_spouse),
    ...(draft.has_spouse === 'yes'
      ? [...personErrors(draft, 'spouse'), ...required('spouse_applying', draft.spouse_applying)]
      : []),
    ...draft.income.flatMap((item, i) => {
      const id = (name: string) => `income-${i}-${name}`;
      const hourly = item.frequency === 'hourly';
      return [
        ...required(id('person'), who.includes(item.person as Who) ? item.person : ''),
        ...required(id('type'), item.type),
        ...moneyError(id('amount'), item.amount),
        ...required(id('frequency'), item.frequency),
        ...(hourly && parseHours(item.hours_per_week.trim()) === null
          ? [
              {
                code: item.hours_per_week.trim() ? 'hours' : 'required',
                id: id('hours_per_week'),
              } as const,
            ]
          : []),
        ...(item.type === 'self_employment'
          ? moneyError(id('business_expenses'), item.business_expenses, false)
          : []),
      ];
    }),
    ...draft.resources.flatMap((item, i) => {
      const id = (name: string) => `resources-${i}-${name}`;
      const owner = item.owner === 'both' ? (draft.has_spouse === 'yes' ? 'both' : '') : item.owner;
      return [
        ...required(id('owners'), owner && (owner === 'both' || who.includes(owner)) ? owner : ''),
        ...required(id('type'), item.type),
        ...moneyError(id('value'), item.value),
      ];
    }),
    ...(draft.kind === 'msp'
      ? [
          ...required('extra_help', draft.extra_help),
          ...(draft.extra_help === 'yes'
            ? dateError('extra_help_filed_on', draft.extra_help_filed_on)
            : []),
        ]
      : []),
  ];
}

// -- the request --------------------------------------------------------------------------------

const yesNo = (answer: YesNo): boolean | null => (answer ? answer === 'yes' : null);

function personRequest(draft: SsiDraft, who: Who): SsiPersonRequest {
  const p = draft[who];
  const partB = yesNo(p.part_b);
  const found = (
    [
      ['disabled', p.disabled_by],
      ['blind', p.blind_by],
    ] as const
  ).flatMap(([type, by]) => (by ? [{ type, found_by: by }] : []));
  const asked = {
    ref: who,
    given_name: p.given_name.trim(),
    family_name: p.family_name.trim(),
    birth_date: p.birth_date,
    citizenship_status: p.citizenship_status,
    disabled: p.disabled === 'yes',
    applying: who === 'applicant' || draft.spouse_applying === 'yes',
  };
  if (draft.kind === 'ead') return { ...asked, findings: found };
  return {
    ...asked,
    medicare: {
      part_a: p.part_a || null,
      part_b: partB,
      // Asked only of someone with Part B, and someone without Part A.
      part_b_immunosuppressive_only: partB ? yesNo(p.part_b_immunosuppressive_only) : null,
      may_buy_part_a_after_work: p.part_a === 'none' ? yesNo(p.may_buy_part_a_after_work) : null,
    },
  };
}

/** The request for a draft that `validate` found nothing wrong with. */
export function toRequest(draft: SsiDraft): SsiApplicationRequest {
  const spouse = draft.has_spouse === 'yes';
  const filed = draft.extra_help === 'yes';
  const request: SsiApplicationRequest = {
    application_date: draft.application_date,
    applicant: 'applicant',
    people: people(draft).map((who) => personRequest(draft, who)),
    spouse: spouse ? 'spouse' : null,
    income: draft.income.map((item) => ({
      person: item.person,
      type: item.type,
      amount: parseMoney(item.amount) as string,
      frequency: item.frequency,
      ...(item.frequency === 'hourly' && { hours_per_week: item.hours_per_week.trim() }),
      ...(item.type === 'self_employment' &&
        item.business_expenses.trim() && {
          business_expenses: parseMoney(item.business_expenses) as string,
        }),
    })),
    resources: draft.resources.map((item) => ({
      owners: item.owner === 'both' ? ['applicant', 'spouse'] : [item.owner],
      type: item.type,
      value: parseMoney(item.value) as string,
    })),
    submission_key: draft.submission_key,
  };
  if (draft.kind === 'ead') return request;
  return {
    ...request,
    extra_help_filed_on: filed ? draft.extra_help_filed_on : null,
    objected_to_msp_application: filed ? yesNo(draft.objected) : null,
  };
}

/** Ties an error the API returned to the field it is about, through its `loc`. A field that
 * isn't on the page (an owner of a resource, say) is the nearest one that is. */
export function fromIssue({ loc, msg }: ApiIssue, onPage: (id: string) => boolean): FormError {
  const path = loc.slice(1).map(String); // loc[0] is "body"
  for (let n = path.length; n > 0; n--) {
    const id = path.slice(0, n).join('-');
    if (onPage(id)) return { code: 'server', id, detail: msg };
  }
  return { code: 'server', id: null, detail: msg };
}
