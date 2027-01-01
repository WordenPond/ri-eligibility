/** What a question of the application forms is made of. */
export const UNKNOWN = 'unknown';
/** They have a number. Only a worker can record it, so this is not sent. */
export const HAS_NUMBER = 'has_number';

export interface Question {
  name: string;
  kind:
    | 'yesNo'
    | 'choice'
    | 'hours'
    | 'text'
    | 'state'
    | 'zip5'
    | 'date'
    | 'dueDate'
    | 'number'
    | 'person'
    | 'ssn'
    | 'phone'
    | 'many';
  /** Translation keys. */
  label: string;
  hint?: string;
  /** The choices, and where the locale files have them. Those of a `number` or a `person` need no
   * words: they are the numbers, and the people by ref. */
  values?: readonly string[];
  words?: string;
  /** Where it goes in the request: under `household`, or under the person. */
  path: string[];
  /** Whether it can be left empty. */
  optional?: boolean;
  /** Whether "I don't know" is one of the choices. */
  knowable?: boolean;
  /** What leaving it empty says, when that is more than "leave open". A translation key. */
  empty?: string;
  /** Asked only to know what to ask next. */
  unsent?: boolean;
  /** How long a `text` answer may be, when not 60 characters. */
  limit?: number;
  /** Nobody has to answer it, and it never decides anything: left out of review unless answered. */
  voluntary?: boolean;
  /** The `many` choices that can't be chosen with another. */
  alone?: readonly string[];
}

/** A `many` answer is the values chosen, kept as text with commas between them. */
export const chosen = (text: string): string[] => (text ? text.split(',').filter(Boolean) : []);

export const yesNo = (path: string[], label: string, hint?: string): Question => ({
  name: path.at(-1) as string,
  kind: 'yesNo',
  label,
  hint,
  path,
});
/** Age on a day, both as YYYY-MM-DD. */
export function ageOn(birth: string, on: string): number {
  const years = Number(on.slice(0, 4)) - Number(birth.slice(0, 4));
  return on.slice(5) < birth.slice(5) ? years - 1 : years;
}

/** The answer as it stands: one naming someone who is no longer a choice (removed from the
 * household, or no longer a spouse) is no answer, though it was typed once. */
export function currentAnswer(question: Question, text: string): string {
  if (question.kind !== 'person' || !text || !question.values) return text;
  return question.values.includes(text) ? text : '';
}
