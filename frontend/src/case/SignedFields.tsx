import { useTranslation } from 'react-i18next';

import { RadioField, SelectField, TextField } from '../components/fields';
import {
  METHODS,
  signedId,
  signersFor,
  type Method,
  type SignedBy,
  type SignedDraft,
} from '../lib/signedForms';

/** Who signed a form a worker took in, their name, how, and when. `names`: the name each kind of
 * signer probably has, filled in for the worker to check. */
export function SignedFields({
  said,
  onChange,
  snap,
  names = {},
  required = false,
}: {
  said: SignedDraft;
  onChange: (said: SignedDraft) => void;
  snap: boolean;
  names?: Partial<Record<SignedBy, string>>;
  required?: boolean;
}) {
  const { t } = useTranslation();
  const label = (field: string) => t(`signedForms.fields.${field}`);

  function choose(value: string) {
    const signed_as = value as SignedDraft['signed_as'];
    const filledIn = !said.name || Object.values(names).includes(said.name);
    const name = filledIn ? ((signed_as && names[signed_as]) ?? '') : said.name;
    onChange({ ...said, signed_as, name });
  }

  return (
    <>
      <SelectField
        id={signedId('signed_as')}
        label={label('signed_as')}
        hint={t('signedForms.signedAsHint')}
        required={required}
        blank={required ? undefined : t('signedForms.notSigned')}
        value={said.signed_as}
        onChange={choose}
        options={signersFor(snap).map((value) => ({
          value,
          label: t(`signedForms.signers.${value}`),
        }))}
      />
      {said.signed_as && (
        <>
          <TextField
            id={signedId('name')}
            label={label('name')}
            hint={t(
              said.signed_as === 'representative'
                ? 'signedForms.representativeHint'
                : snap
                  ? 'signedForms.nameHintSnap'
                  : 'signedForms.nameHint',
            )}
            value={said.name}
            maxLength={200}
            onChange={(name) => onChange({ ...said, name })}
          />
          <RadioField
            id={signedId('method')}
            label={label('method')}
            value={said.method}
            onChange={(method) => onChange({ ...said, method: method as Method })}
            options={METHODS.map((value) => ({
              value,
              label: t(`signedForms.methods.${value}`),
            }))}
          />
          <TextField
            id={signedId('signed_on')}
            type="date"
            label={label('signed_on')}
            value={said.signed_on}
            onChange={(signed_on) => onChange({ ...said, signed_on })}
          />
        </>
      )}
    </>
  );
}
