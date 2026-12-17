/** National Accuracy Clearinghouse fixtures (#37), for a synthetic household. */
import type { Nac, NacMatch, NacNotice } from '../lib/nac';
import { APPLICATION_ID } from './intake';
import { ANA } from './decisions';

export const MATCH_ID = 'nac-match-1';

export const nacMatch = (more: Partial<NacMatch> = {}): NacMatch => ({
  match_id: MATCH_ID,
  months: ['2026-11-01'],
  vulnerable: false,
  initiated_on: '2026-11-05',
  resolution: null,
  resolved_on: null,
  shared_on: '2026-11-05',
  notice_given_on: null,
  ...more,
});

export const nac = (matches: NacMatch[] = []): Nac => ({
  people: [
    {
      person_id: ANA,
      event: 'application',
      queried_on: '2026-11-05',
      waiting_for: [],
      matches,
    },
  ],
});

export const nacNotice = (language: string, more: Partial<NacNotice> = {}): NacNotice => ({
  application_id: APPLICATION_ID,
  person_id: ANA,
  match_id: MATCH_ID,
  language,
  wording_version: 1,
  draft: false,
  given: false,
  dated: '2026-11-10',
  respond_by: '2026-11-20',
  addressee: 'Ana Prueba',
  title: `Match notice title (${language})`,
  disclaimers: [`Not official (${language})`],
  sections: [
    {
      id: 'found',
      heading: `What we found (${language})`,
      passages: [{ text: `Found text (${language})`, items: [], lines: [], sources: [] }],
    },
  ],
  contacts: [{ label: 'SNAP office', name: null, phone: '401-555-0100' }],
  ...more,
});
