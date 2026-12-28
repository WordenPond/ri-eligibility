import { useQuery } from '@tanstack/react-query';

import { useAuth } from './useAuth';

/**
 * Reads people's data for the signed-in user. The API records every read as a disclosure, so the
 * page reads once, not again on focus or after an error. Nothing is kept once the page closes or
 * the user signs out.
 */
export function usePrivateQuery<T>(key: string[], read: (token: string) => Promise<T>) {
  const { user } = useAuth();
  return useQuery({
    queryKey: privateKey(user?.profile.sub, key),
    queryFn: () => read(user?.access_token as string),
    enabled: !!user,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
}

/** The cache key of a ``usePrivateQuery`` read: what to invalidate once it has changed. */
export function privateKey(sub: string | undefined, key: string[]): (string | undefined)[] {
  return ['private', sub, ...key];
}
