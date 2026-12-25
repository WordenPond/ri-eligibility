import { useQueryClient } from '@tanstack/react-query';

import { useAuth } from '../auth/useAuth';

/** Reads a person's case and records again, after something was recorded on their page. */
export function useCaseChanged(personId: string) {
  const { user } = useAuth();
  const client = useQueryClient();
  return () => {
    for (const key of ['person-case', 'person-history'])
      void client.invalidateQueries({ queryKey: ['private', user?.profile.sub, key, personId] });
  };
}
