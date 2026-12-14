import { SelectField } from '../components/fields';
import { PROOFS } from '../lib/snapAnswers';
import type { RecordWords } from './useRecordWords';

/** Who or what proves or contradicts something. */
export function SourceField({
  words,
  ...field
}: {
  id: string;
  label: string;
  hint?: string;
  value: string;
  onChange: (value: string) => void;
  words: RecordWords;
}) {
  const options = PROOFS.map((value) => ({ value, label: words.source(value) }));
  return <SelectField {...field} options={options} />;
}
