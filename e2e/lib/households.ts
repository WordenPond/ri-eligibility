/** Generated people only (`python -m app.synthetic`): never write a person by hand. */
import { readFileSync } from 'node:fs';

interface Amount {
  person_ref?: string;
  type: string;
  amount: string;
  frequency: string;
}
export interface Household {
  archetype: string;
  address: { line1: string; city: string; state: string; zip: string };
  people: {
    person_ref: string;
    given_name: string;
    family_name: string;
    date_of_birth: string;
    disabled: boolean;
  }[];
  income: Amount[];
  expenses: Amount[];
  resources: { owners: string[]; type: string; value: string }[];
}

const FILE = '../api/tests/fixtures/synthetic/households.json';

export function household(archetype: string): Household {
  const { households } = JSON.parse(readFileSync(FILE, 'utf8')) as { households: Household[] };
  const found = households.find((h) => h.archetype === archetype);
  if (!found) throw new Error(`no generated household is a ${archetype}`);
  // The forms have one kind of Social Security (app/demo.py says the same).
  const income = found.income.map((row) => ({
    ...row,
    type: row.type.replace(/^social_security_.*/, 'social_security'),
  }));
  return { ...found, income };
}
