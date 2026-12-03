import type { RemoteState } from "@zogo/ui";

/** The part of a TanStack query result that a data region needs. */
export interface QueryLike<T> {
  readonly isPending: boolean;
  readonly isError: boolean;
  readonly error: unknown;
  readonly data: T | undefined;
}

/** Maps a query result to the loading/error/success state that RemoteView renders. */
export function toRemoteState<T>(query: QueryLike<T>): RemoteState<T> {
  if (query.isError) return { status: "error", error: query.error };
  if (query.isPending || query.data === undefined) return { status: "loading" };
  return { status: "success", data: query.data };
}
