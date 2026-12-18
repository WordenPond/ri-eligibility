import { act, render, renderHook, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import i18n from '../i18n';
import { ANA, input, step } from '../test/decisions';
import { Explanation } from './Explanation';
import { useWords } from './useWords';

afterEach(() => act(() => i18n.changeLanguage('en')));

const PEOPLE = [{ id: ANA, given_name: 'Ana', family_name: 'Prueba' }];

// A step of the SSI method as the API gives it: notes in English beside values with words (#254).
const COUNTED = step('Countable income under the SSI method', 'pass', {
  children: [
    step('Countable income (SSI method)', 'pass', {
      inputs: [
        input('income_1_wages', '300'),
        input('countable_income', '1180'),
        input('income_explained', ['general exclusion: 20 excluded']),
      ],
    }),
  ],
});

function show() {
  const words = renderHook(() => useWords(PEOPLE)).result.current;
  return render(<Explanation trace={COUNTED} words={words} />);
}

describe('the explanation of an SSI-method decision', () => {
  it('has Spanish words for its steps and values, and marks the English notes as English', async () => {
    await act(() => i18n.changeLanguage('es'));
    show();
    expect(screen.getAllByText(/Ingreso que cuenta según el método de SSI/)[0]).toBeInTheDocument();
    expect(screen.getByText(/Ingreso 1: Sueldo o salario/)).toBeInTheDocument();
    expect(screen.getByText(/Cómo se contó el ingreso/)).toBeInTheDocument();
    expect(screen.getByText('general exclusion: 20 excluded')).toHaveAttribute('lang', 'en');
    expect(screen.queryByText(/Countable income/)).toBeNull();
  });
});
