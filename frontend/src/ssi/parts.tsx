/** Pieces of the application forms of the programs counted by the SSI method. */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';

import { Button } from '../components/Button';
import type { RowWords } from './words';

export type Change<T> = (change: Partial<T>) => void;

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="mb-8">
      <legend className="mb-4 text-xl font-bold">{title}</legend>
      {children}
    </fieldset>
  );
}

/** Rows of answers, each with a button to remove it, and one to add another. The button that adds
 * has the id `add-${section}`, so focus can go back to it. */
export function Rows<T extends { key: string }>({
  section,
  words,
  rows,
  onAdd,
  onRemove,
  children,
}: {
  section: string;
  words: (t: TFunction) => RowWords;
  rows: T[];
  onAdd: () => void;
  onRemove: (index: number) => void;
  children: (row: T, index: number) => ReactNode;
}) {
  const { t } = useTranslation();
  const said = words(t);
  return (
    <>
      {rows.length === 0 && <p className="mb-4">{said.none}</p>}
      {rows.map((row, i) => {
        const name = said.row(i + 1);
        return (
          <div key={row.key} className="mb-6 border-l-4 border-slate-300 pl-4">
            <h3 className="mb-2 font-semibold">{name}</h3>
            {children(row, i)}
            <Button onClick={() => onRemove(i)}>{t('intake.remove', { row: name })}</Button>
          </div>
        );
      })}
      <Button id={`add-${section}`} onClick={onAdd}>
        {said.add}
      </Button>
    </>
  );
}
