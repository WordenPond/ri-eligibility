/** Who signed what a worker took in (#42): docs/architecture/signed-forms.md. An application and a
 * Medicaid renewal form are signed under penalty of perjury (42 CFR 435.907(f), 435.916(a)(3);
 * 7 CFR 273.2(c)(7)). */
import { today } from '../intake/draft';
import { apiGet, apiPost } from './api';

export const SIGNERS = ['applicant', 'household_member', 'responsible', 'representative'] as const;
export type SignedBy = (typeof SIGNERS)[number];
export const METHODS = ['handwritten', 'telephone', 'electronic'] as const;
export type Method = (typeof METHODS)[number];
export type SignableForm = 'application' | 'renewal';

/** For SNAP an adult in the household or their representative signs (273.2(c)(7)(iv)). */
export const signersFor = (snap: boolean): readonly SignedBy[] =>
  snap ? SIGNERS.filter((s) => s !== 'responsible') : SIGNERS;

export interface Signed {
  signed_as: SignedBy;
  name: string;
  method: Method;
  signed_on: string;
}

/** What is typed. Nobody chosen: not signed, or not known. */
export interface SignedDraft {
  signed_as: SignedBy | '';
  name: string;
  method: Method | '';
  signed_on: string;
}

export const unsigned = (): SignedDraft => ({
  signed_as: '',
  name: '',
  method: '',
  signed_on: '',
});

export const signedId = (field: keyof Signed): string => `signed-${field}`;

export interface SignedError {
  id: string;
  field: keyof Signed;
  code: 'required' | 'date' | 'futureDate';
}

/** What is left out of a signature someone started to enter. */
export function signedErrors(said: SignedDraft): SignedError[] {
  if (!said.signed_as) return [];
  const wrong = (field: keyof Signed, code: SignedError['code']) => ({
    id: signedId(field),
    field,
    code,
  });
  return [
    ...(said.name.trim() ? [] : [wrong('name', 'required')]),
    ...(said.method ? [] : [wrong('method', 'required')]),
    ...(!said.signed_on
      ? [wrong('signed_on', 'date')]
      : said.signed_on > today()
        ? [wrong('signed_on', 'futureDate')]
        : []),
  ];
}

/** As the API takes it, once `signedErrors` finds nothing; null when nobody was chosen. */
export const toSigned = (said: SignedDraft): Signed | null =>
  said.signed_as ? ({ ...said, name: said.name.trim() } as Signed) : null;

export interface SignedForm extends Signed {
  id: string;
  person_id: string;
  form: SignableForm;
  /** The month a renewal form is for, and the day it came. */
  month: string | null;
  received_on: string | null;
  /** A representative's: whether anyone had named them to sign it. Null for anyone else. */
  named: boolean | null;
}

export interface SignedForms {
  /** How it was signed when it was filed online. */
  online: { signed_as: 'applicant' | 'representative'; name: string; signed_at: string } | null;
  forms: SignedForm[];
  representatives: { name: string; forms: SignableForm[] }[];
}

export type NewSignedForm = Signed & {
  form: SignableForm;
  month?: string;
  received_on?: string;
  person_id?: string;
};

const pathOf = (application: string): string =>
  `/v1/signed-forms/${encodeURIComponent(application)}`;

export const getSignedForms = (application: string, token: string): Promise<SignedForms> =>
  apiGet(pathOf(application), undefined, token);

export const recordSignedForm = (
  application: string,
  body: NewSignedForm,
  token: string,
): Promise<SignedForms> => apiPost(pathOf(application), body, token);

/** It was recorded in error. Its history is kept. */
export const retractSignedForm = (
  application: string,
  id: string,
  token: string,
): Promise<SignedForms> =>
  apiPost(`${pathOf(application)}/${encodeURIComponent(id)}/retraction`, {}, token);
