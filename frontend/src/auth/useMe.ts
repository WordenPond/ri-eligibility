import { useQuery } from '@tanstack/react-query';

import { getMe } from '../lib/api';
import { useAuth } from './useAuth';

/**
 * The signed-in user's profile and permissions. Keyed by user, not by access token: the token is
 * renewed every few minutes, and a new key would drop the data and unmount whatever depends on it.
 */
export function useMe() {
  const { status, user } = useAuth();
  const token = user?.access_token;
  return useQuery({
    queryKey: ['me', user?.profile.sub],
    queryFn: () => getMe(token as string),
    enabled: status === 'signedIn' && !!token,
    retry: false,
  });
}
