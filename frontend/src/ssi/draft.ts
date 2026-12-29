/**
 * An application being entered for a program counted by the SSI method (#48): a Medicare Savings
 * Program (docs/architecture/msp-application.md) or Medicaid for elders and adults with
 * disabilities (ead-application.md). Held in the page's memory only, never written anywhere.
 *
 * They share the people, income and resources. MSP adds each person's Medicare and the
 * applicant's Extra Help; EAD adds who found each person blind or disabled; long-term services and
 * supports (ltss-application.md) add the applicant's care, Medicare, medical expenses, transfers,
 * the months before the application and what the patient share needs. Only the applicant is
 * decided on it: a spouse is the community spouse, unless they ask for long-term care too, on an
 * application of their own (#42).
 *
 * Every field's id is the place of its answer in the request (`people-0-medicare-part_a`), so an
 * error the API returns at `["body", "people", 0, "medicare", "part_a"]` is shown at that field.
 */
import type { ApiIssue } from '../lib/api';
import {
  assessedBy,
  HEALTH_INSURANCE,
  SPECIAL_NEEDS,
  type CareSetting,
  type FindingSource,
  type LevelOfCare,
  type LtssRequest,
  type ShareRequest,
  type SpecialNeed,
  type SsiApplicationRequest,
  type SsiKind,
  type SsiPersonRequest,
} from '../lib/ssiApplications';
import { signedErrors, toSigned, unsigned, type SignedDraft } from '../lib/signedForms';
import { parseHours, parseMoney, today, type YesNo } from '../intake/draft';
import { emptyStatus, isNoncitizen, statusRequest, type StatusDraft } from './status';

export type { YesNo };

export type PartA = '' | 'premium_free' | 'bought' | 'none';
/** Who receives an income, or owns a resource. */
export type Who = 'applicant' | 'spouse';

export interface PersonDraft extends StatusDraft {
  given_name: string;
  family_name: string;
  birth_date: string;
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

export interface TransferDraft {
  key: string;
  by: Who | '';
  transferred_on: string;
  equity_value: string;
  received: string;
  returned: string;
  exemption: string;
}

export interface CostDraft {
  key: string;
  person: Who | '';
  type: string;
  amount: string;
}

export type Living = '' | 'own' | 'anothers' | 'assisted_living';

/** What an LTSS application adds. The applicant's Part A and Part B are theirs, on the person. */
export interface LtssDraft {
  setting: CareSetting | '';
  assessed: YesNo;
  level: LevelOfCare | '';
  assessed_on: string;
  medical_expenses: string;
  transfers: TransferDraft[];
  /** Whether the applicant can't say yet if anything was given away: then it is asked later. */
  transfers_open: boolean;
  /** The first day of the first month before the application to cover, or empty. */
  retroactive_from: string;
  /** Whether the answers of the patient share are entered now. */
  share: YesNo;
  ssi_1619b: YesNo;
  dependent_family: YesNo;
  living: Living;
  double_room: YesNo;
  facility_name: string;
  admitted_on: string;
  /** The facility's National Provider Identifier, if known: ten digits (#50). */
  facility_npi: string;
  costs: CostDraft[];
  spousal_allowance_ordered: string;
  special: Record<SpecialNeed, string>;
  return_certified: YesNo;
  someone_at_home: YesNo;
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
  ltss: LtssDraft;
  /** Who signed it, if anyone has yet. */
  signed: SignedDraft;
  submission_key: string;
}

const ltss = (): LtssDraft => ({
  setting: '',
  assessed: '',
  level: '',
  assessed_on: '',
  medical_expenses: '',
  transfers: [],
  transfers_open: false,
  retroactive_from: '',
  share: '',
  ssi_1619b: '',
  dependent_family: '',
  living: '',
  double_room: '',
  facility_name: '',
  admitted_on: '',
  facility_npi: '',
  costs: [],
  spousal_allowance_ordered: '',
  special: Object.fromEntries(SPECIAL_NEEDS.map((need) => [need, ''])) as Record<
    SpecialNeed,
    string
  >,
  return_certified: '',
  someone_at_home: '',
});

const person = (): PersonDraft => ({
  given_name: '',
  family_name: '',
  birth_date: '',
  ...emptyStatus(),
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
  ltss: ltss(),
  signed: unsigned(),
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

export const newTransfer = (): TransferDraft => ({
  key: crypto.randomUUID(),
  by: '',
  transferred_on: '',
  equity_value: '',
  received: '',
  returned: '',
  exemption: '',
});

export const newCost = (): CostDraft => ({
  key: crypto.randomUUID(),
  person: '',
  type: '',
  amount: '',
});

/** Care at home, rather than in an institution. */
export const atHome = (care: LtssDraft) => care.setting === 'home_and_community';
/** A spouse who doesn't ask for long-term care themself (210-RICR-50-00-8 section 8.4(A)(13)). */
export const spouseAtHome = (draft: SsiDraft) =>
  draft.has_spouse === 'yes' && draft.spouse_applying !== 'yes';
/** Whose transfers and costs go on an LTSS application: a spouse who asks too has their own. */
export const caredFor = (draft: SsiDraft): Who[] =>
  spouseAtHome(draft) ? ['applicant', 'spouse'] : ['applicant'];
/** The questions of a home nobody was left in, in an institution. */
export const asksHome = (draft: SsiDraft) =>
  draft.ltss.setting !== '' && !atHome(draft.ltss) && !spouseAtHome(draft);

export const newResource = (): ResourceDraft => ({
  key: crypto.randomUUID(),
  owner: '',
  type: '',
  value: '',
});

/** The people on the application, in the order of the request: the applicant, then a spouse. */
export const people = (draft: SsiDraft): Who[] =>
  draft.has_spouse === 'yes' ? ['applicant', 'spouse'] : ['applicant'];

export const isApplying = (draft: SsiDraft, who: Who) =>
  who === 'applicant' || draft.spouse_applying === 'yes';

export const personId = (who: Who, name: string) => `people-${who === 'applicant' ? 0 : 1}-${name}`;
export const medicareId = (who: Who, name: string) => personId(who, `medicare-${name}`);
export const findingId = (who: Who, type: 'disabled' | 'blind') =>
  personId(who, `findings-${type}`);

// -- checks before sending ----------------------------------------------------------------------

export type ErrorCode = 'required' | 'date' | 'futureDate' | 'amount' | 'hours' | 'npi' | 'server';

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

/** What is wrong with the answers about a status, or left out of them. */
export const statusErrors = (said: StatusDraft, id: (name: string) => string): FormError[] => [
  ...required(id('citizenship_status'), said.citizenship_status),
  ...(isNoncitizen(said.citizenship_status)
    ? [
        ...dateError(id('status_since'), said.status_since, false),
        ...required(id('military_connection'), said.military_connection),
      ]
    : []),
];

function personErrors(draft: SsiDraft, who: Who): FormError[] {
  const p = draft[who];
  const id = (name: string) => personId(who, name);
  return [
    ...required(id('given_name'), p.given_name.trim()),
    ...required(id('family_name'), p.family_name.trim()),
    ...dateError(id('birth_date'), p.birth_date),
    ...(isApplying(draft, who) ? statusErrors(p, id) : []),
    ...required(id('disabled'), p.disabled),
  ];
}

export function moneyError(id: string, text: string, needed = true): FormError[] {
  if (!text.trim()) return needed ? [{ code: 'required', id }] : [];
  return parseMoney(text) === null ? [{ code: 'amount', id }] : [];
}

/** Both answers or neither. */
function pairErrors(first: [string, string], second: [string, string]): FormError[] {
  if (!first[1] === !second[1]) return [];
  return required(first[0], first[1]).concat(required(second[0], second[1]));
}

export function transferErrors(transfers: TransferDraft[], who: Who[]): FormError[] {
  return transfers.flatMap((item, i) => {
    const id = (name: string) => `transfers-${i}-${name}`;
    return [
      ...required(id('by'), who.includes(item.by as Who) ? item.by : ''),
      ...dateError(id('transferred_on'), item.transferred_on),
      ...moneyError(id('equity_value'), item.equity_value),
      ...moneyError(id('received'), item.received, false),
      ...moneyError(id('returned'), item.returned, false),
    ];
  });
}

function ltssErrors(draft: SsiDraft): FormError[] {
  const care = draft.ltss;
  return [
    ...required('setting', care.setting),
    ...required('level_of_care', care.assessed),
    ...(care.assessed === 'yes'
      ? [
          ...required('level_of_care-level', care.level),
          ...dateError('level_of_care-assessed_on', care.assessed_on, false),
        ]
      : []),
    ...moneyError('medical_expenses', care.medical_expenses, false),
    ...(care.transfers_open ? [] : transferErrors(care.transfers, caredFor(draft))),
    ...required('share', care.share),
    ...(care.share === 'yes' ? shareErrors(draft) : []),
  ];
}

export function shareErrors(draft: SsiDraft): FormError[] {
  const care = draft.ltss;
  const who = caredFor(draft);
  const home = atHome(care);
  return [
    ...required('share-ssi_1619b', care.ssi_1619b),
    ...required('share-dependent_family', care.dependent_family),
    ...(home ? required('share-living', care.living) : []),
    ...(!home && care.setting
      ? [
          ...pairErrors(
            ['share-facility-name', care.facility_name.trim()],
            ['share-facility-admitted_on', care.admitted_on],
          ),
          ...(care.admitted_on ? dateError('share-facility-admitted_on', care.admitted_on) : []),
          ...(care.facility_npi.trim() && !/^\d{10}$/.test(care.facility_npi.trim())
            ? [{ code: 'npi' as const, id: 'share-facility-npi' }]
            : []),
        ]
      : []),
    ...care.costs.flatMap((item, i) => {
      const id = (name: string) => `share-expenses-${i}-${name}`;
      const fits = item.type && (item.type !== HEALTH_INSURANCE || item.person === 'applicant');
      return [
        ...required(id('person'), who.includes(item.person as Who) ? item.person : ''),
        ...required(id('type'), fits ? item.type : ''),
        ...moneyError(id('amount'), item.amount),
      ];
    }),
    ...(spouseAtHome(draft)
      ? moneyError('share-spousal_allowance_ordered', care.spousal_allowance_ordered, false)
      : []),
    ...SPECIAL_NEEDS.flatMap((need) =>
      moneyError(`share-special-${need}`, care.special[need], false),
    ),
    ...(asksHome(draft)
      ? pairErrors(
          ['share-home-return_certified', care.return_certified],
          ['share-home-someone_at_home', care.someone_at_home],
        )
      : []),
  ];
}

/** What has to be fixed in rows of income, for the people on the application. */
export function incomeErrors(income: IncomeDraft[], who: Who[]): FormError[] {
  return income.flatMap((item, i) => {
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
  });
}

/** What has to be fixed in rows of resources: owned by both only when there is a spouse. */
export function resourceErrors(resources: ResourceDraft[], who: Who[]): FormError[] {
  return resources.flatMap((item, i) => {
    const id = (name: string) => `resources-${i}-${name}`;
    const owner = item.owner === 'both' ? (who.includes('spouse') ? 'both' : '') : item.owner;
    return [
      ...required(id('owners'), owner && (owner === 'both' || who.includes(owner)) ? owner : ''),
      ...required(id('type'), item.type),
      ...moneyError(id('value'), item.value),
    ];
  });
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
    ...incomeErrors(draft.income, who),
    ...resourceErrors(draft.resources, who),
    ...(draft.kind === 'ltss' ? ltssErrors(draft) : []),
    ...(draft.kind === 'msp'
      ? [
          ...required('extra_help', draft.extra_help),
          ...(draft.extra_help === 'yes'
            ? dateError('extra_help_filed_on', draft.extra_help_filed_on)
            : []),
        ]
      : []),
    ...signedErrors(draft.signed).map(({ id, code }) => ({ id, code })),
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
    ...(isApplying(draft, who) && statusRequest(p)),
    disabled: p.disabled === 'yes',
    applying: isApplying(draft, who),
  };
  if (draft.kind === 'ead') return { ...asked, findings: found };
  if (draft.kind === 'ltss') return asked;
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

/** Rows of income as the API takes them, once `incomeErrors` found nothing wrong. */
export const incomeRequest = (income: IncomeDraft[]): SsiApplicationRequest['income'] =>
  income.map((item) => ({
    person: item.person,
    type: item.type,
    amount: parseMoney(item.amount) as string,
    frequency: item.frequency,
    ...(item.frequency === 'hourly' && { hours_per_week: item.hours_per_week.trim() }),
    ...(item.type === 'self_employment' &&
      item.business_expenses.trim() && {
        business_expenses: parseMoney(item.business_expenses) as string,
      }),
  }));

/** Rows of resources as the API takes them, once `resourceErrors` found nothing wrong. */
export const resourceRequest = (resources: ResourceDraft[]): SsiApplicationRequest['resources'] =>
  resources.map((item) => ({
    owners: item.owner === 'both' ? ['applicant', 'spouse'] : [item.owner],
    type: item.type,
    value: parseMoney(item.value) as string,
  }));

/** The request for a draft that `validate` found nothing wrong with. */
export function toRequest(draft: SsiDraft): SsiApplicationRequest {
  const spouse = draft.has_spouse === 'yes';
  const filed = draft.extra_help === 'yes';
  const signed = toSigned(draft.signed);
  const request: SsiApplicationRequest = {
    application_date: draft.application_date,
    applicant: 'applicant',
    people: people(draft).map((who) => personRequest(draft, who)),
    spouse: spouse ? 'spouse' : null,
    income: incomeRequest(draft.income),
    resources: resourceRequest(draft.resources),
    submission_key: draft.submission_key,
    ...(signed && { signed }),
  };
  if (draft.kind === 'ead') return request;
  if (draft.kind === 'ltss') return { ...request, ...ltssRequest(draft) };
  return {
    ...request,
    extra_help_filed_on: filed ? draft.extra_help_filed_on : null,
    objected_to_msp_application: filed ? yesNo(draft.objected) : null,
  };
}

const money = (text: string) => parseMoney(text) as string;
const optionalMoney = (text: string) => (text.trim() ? money(text) : null);

export function shareRequest(draft: SsiDraft): ShareRequest {
  const care = draft.ltss;
  const home = atHome(care);
  const special = Object.fromEntries(
    SPECIAL_NEEDS.filter((need) => care.special[need].trim()).map((need) => [
      need,
      money(care.special[need]),
    ]),
  );
  return {
    living: home ? (care.living as Exclude<Living, ''>) : null,
    double_room: home && care.living === 'assisted_living' ? yesNo(care.double_room) : null,
    ssi_1619b: care.ssi_1619b === 'yes',
    dependent_family: care.dependent_family === 'yes',
    facility:
      !home && care.facility_name.trim()
        ? {
            name: care.facility_name.trim(),
            admitted_on: care.admitted_on,
            ...(care.facility_npi.trim() && { npi: care.facility_npi.trim() }),
          }
        : null,
    expenses: care.costs.map((item) => ({
      person: item.person,
      type: item.type,
      amount: money(item.amount),
    })),
    spousal_allowance_ordered: spouseAtHome(draft)
      ? optionalMoney(care.spousal_allowance_ordered)
      : null,
    special: Object.keys(special).length ? special : null,
    home:
      asksHome(draft) && care.return_certified
        ? {
            return_certified: care.return_certified === 'yes',
            someone_at_home: care.someone_at_home === 'yes',
          }
        : null,
  };
}

export const transfersRequest = (transfers: TransferDraft[]) =>
  transfers.map((item) => ({
    by: item.by,
    transferred_on: item.transferred_on,
    equity_value: money(item.equity_value),
    ...(item.received.trim() && { received: money(item.received) }),
    ...(item.returned.trim() && { returned: money(item.returned) }),
    ...(item.exemption && { exemption: item.exemption }),
  }));

function ltssRequest(draft: SsiDraft): LtssRequest & Pick<SsiApplicationRequest, 'medicare'> {
  const care = draft.ltss;
  const level = care.assessed === 'yes' ? (care.level as LevelOfCare) : null;
  return {
    setting: care.setting as CareSetting,
    level_of_care: level && {
      level,
      assessed_by: assessedBy(level),
      assessed_on: care.assessed_on || null,
    },
    medicare: {
      part_a: draft.applicant.part_a || null,
      part_b: yesNo(draft.applicant.part_b),
    },
    medical_expenses: optionalMoney(care.medical_expenses),
    transfers: care.transfers_open ? null : transfersRequest(care.transfers),
    retroactive_from: care.retroactive_from || null,
    share: care.share === 'yes' ? shareRequest(draft) : null,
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
