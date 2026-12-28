/** The words of an LTSS field, from its id, for the error summary; null for another field. */
import type { TFunction } from 'i18next';

const SINGLE: Record<string, string> = {
  setting: 'ltss.apply.fields.setting',
  level_of_care: 'ltss.apply.fields.assessed',
  'level_of_care-level': 'ltss.apply.fields.level',
  'level_of_care-assessed_on': 'ltss.apply.fields.assessed_on',
  medical_expenses: 'ltss.apply.fields.medical_expenses',
  retroactive_from: 'ltss.apply.fields.retroactive_from',
  'medicare-part_a': 'msp.apply.fields.medicare.part_a',
  'medicare-part_b': 'msp.apply.fields.medicare.part_b',
  share: 'ltss.apply.fields.share',
  'share-ssi_1619b': 'ltss.apply.fields.ssi_1619b',
  'share-dependent_family': 'ltss.apply.fields.dependent_family',
  'share-living': 'ltss.apply.fields.living',
  'share-double_room': 'ltss.apply.fields.double_room',
  'share-facility': 'ltss.apply.share.facility',
  'share-facility-name': 'ltss.apply.fields.facility_name',
  'share-facility-admitted_on': 'ltss.apply.fields.admitted_on',
  'share-facility-npi': 'ltss.apply.fields.facility_npi',
  'share-spousal_allowance_ordered': 'ltss.apply.fields.spousal_allowance_ordered',
  'share-home': 'ltss.apply.share.home.title',
  'share-home-return_certified': 'ltss.apply.fields.return_certified',
  'share-home-someone_at_home': 'ltss.apply.fields.someone_at_home',
};

export function ltssLabel(id: string, t: TFunction): string | null {
  const single = SINGLE[id];
  if (single) return t(single);
  let found = /^transfers-(\d+)-(\w+)$/.exec(id);
  if (found) {
    const row = t('ltss.apply.transfers.row', { n: Number(found[1]) + 1 });
    return `${row}, ${t(`ltss.apply.fields.transfers.${found[2]}`)}`;
  }
  found = /^share-expenses-(\d+)-(\w+)$/.exec(id);
  if (found) {
    const row = t('intake.rows.expenses', { n: Number(found[1]) + 1 });
    return `${row}, ${t(`ltss.apply.fields.expenses.${found[2]}`)}`;
  }
  found = /^share-special-(\w+)$/.exec(id);
  return found ? t(`ltss.apply.fields.special.${found[1]}`) : null;
}
