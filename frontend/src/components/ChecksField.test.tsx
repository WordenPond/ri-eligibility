import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { expect, it } from 'vitest';

import { ChecksField } from './fields';

const OPTIONS = ['one', 'two', 'neither'].map((value) => ({ value, label: value }));

function Field() {
  const [value, setValue] = useState('');
  return (
    <>
      <ChecksField
        id="f"
        label="Which?"
        hint="Any of them"
        value={value}
        onChange={setValue}
        options={OPTIONS}
        alone={['neither']}
      />
      <output>{value}</output>
    </>
  );
}

it('takes several answers in the order listed, and one that stands alone', async () => {
  const user = userEvent.setup();
  render(<Field />);
  const pick = (name: string) => user.click(screen.getByRole('checkbox', { name }));
  const chosen = screen.getByRole('status');
  expect(screen.getByRole('group', { name: 'Which?' })).toHaveAccessibleDescription('Any of them');

  await pick('two');
  await pick('one');
  expect(chosen).toHaveTextContent('one,two');
  await pick('neither');
  expect(chosen).toHaveTextContent(/^neither$/);
  await pick('two');
  expect(chosen).toHaveTextContent(/^two$/);
  await pick('two');
  expect(chosen).toBeEmptyDOMElement();
});
