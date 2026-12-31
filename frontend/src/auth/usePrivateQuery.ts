import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { useAuth } from './useAuth';

/**
 * Reads people's data for the signed-in user. The API records every read as a disclosure, so the
 * page reads once, not again on focus or after an error. Nothing is kept once the page closes or
 * the user signs out.
 */
export function usePrivateQuery<T>(
  key: string[],
  read: (token: string) => Promise<T>,
  // Keep what was read on screen while another key is read, so the page doesn't unmount (and
  // lose its focus and open forms) when, say, the day asked about changes.
  // ``every``: read again after that many milliseconds while it says so, such as while a report
  // is being counted; false to stop.
  {
    keepPrevious = false,
    every,
  }: { keepPrevious?: boolean; every?: (found: T | undefined) => number | false } = {},
) {
  const { user } = useAuth();
  return useQuery({
    queryKey: privateKey(user?.profile.sub, key),
    queryFn: () => read(user?.access_token as string),
    placeholderData: keepPrevious ? keepPreviousData : undefined,
    refetchInterval: every ? (query) => every(query.state.data) : undefined,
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
