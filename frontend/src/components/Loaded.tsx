import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import { ApiError } from '../lib/api';

/** What a query found, or that it is still loading, or why there is nothing to show. */
export function Loaded<T>({
  query,
  loading,
  problem,
  children,
}: {
  query: UseQueryResult<T>;
  loading: string;
  /** What to say about a failure. The status is 0 when there was no answer at all. */
  problem: (status: number, type?: string) => string;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <p role="status">{loading}</p>;
  if (query.isError) {
    const { status, issues } =
      query.error instanceof ApiError ? query.error : { status: 0, issues: [] };
    return <p role="alert">{problem(status, issues[0]?.type)}</p>;
  }
  return children(query.data);
}
