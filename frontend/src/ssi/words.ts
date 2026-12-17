import type { TFunction } from 'i18next';

/** What a list of rows says: each row's name, the button that adds one, and none at all. */
export interface RowWords {
  row: (n: number) => string;
  add: string;
  none: string;
}

/** The words of the rows the intake form also has. */
export const rowWords =
  (section: 'income' | 'resources' | 'expenses', none = `ssi.apply.${section}.none`) =>
  (t: TFunction): RowWords => ({
    row: (n) => t(`intake.rows.${section}`, { n }),
    add: t(`intake.add.${section}`),
    none: t(none),
  });
