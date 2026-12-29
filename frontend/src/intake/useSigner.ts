import { useMe } from '../auth/useMe';
import type { Signer } from '../lib/onlineApplication';
import { useIntake, useOnline } from './useIntake';

const ROLES: [string, Signer][] = [
  ['applicant', 'applicant'],
  ['authorized_representative', 'representative'],
];

/** Who signs what this page files online, and whether that is this person's to choose: a sign-in
 * may be an applicant's and a representative's at once. Null until they chose. On the staff's
 * forms nobody signs, and everything reads as for the applicant. */
export function useSigner(): { signer: Signer | null; mayChoose: boolean } {
  const { signedAs } = useIntake();
  const online = useOnline();
  const held = useMe().data?.roles ?? [];
  const may = ROLES.filter(([role]) => held.includes(role)).map(([, signer]) => signer);
  if (!online || may.length === 0) return { signer: 'applicant', mayChoose: false };
  if (may.length === 1) return { signer: may[0] as Signer, mayChoose: false };
  return { signer: signedAs, mayChoose: true };
}
