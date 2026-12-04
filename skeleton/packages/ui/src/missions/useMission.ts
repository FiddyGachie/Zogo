import { useCallback, useEffect, useRef, useState } from "react";
import type {
  MissionDetailResponse,
  MissionEvent,
  MissionEvidenceItem,
  MissionReportResponse,
} from "@zogo/contracts";
import type { MissionClient } from "./missionClient";
import {
  appendEvents,
  clampEventLimit,
  lastSequence,
  orderEvents,
  toErrorState,
  type AsyncState,
} from "./missionState";

export interface AsyncResource<T> {
  readonly state: AsyncState<T>;
  readonly retry: () => void;
}

/**
 * Runs `load` on mount and whenever `key` changes or `retry` is called. `isEmpty` maps a
 * loaded value to the `empty` state. Responses from superseded requests are ignored.
 */
function useAsyncResource<T>(
  key: string,
  load: () => Promise<T>,
  isEmpty: (value: T) => boolean,
): AsyncResource<T> {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const loadRef = useRef(load);
  const emptyRef = useRef(isEmpty);
  loadRef.current = load;
  emptyRef.current = isEmpty;

  useEffect(() => {
    let active = true;
    setState({ status: "loading" });
    loadRef
      .current()
      .then((value) => {
        if (active) setState(emptyRef.current(value) ? { status: "empty" } : { status: "success", data: value });
      })
      .catch((error: unknown) => {
        if (active) setState(toErrorState(error));
      });
    return () => {
      active = false;
    };
  }, [key, attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  return { state, retry };
}

export function useMissionDetail(client: MissionClient, missionId: string): AsyncResource<MissionDetailResponse> {
  return useAsyncResource(missionId, () => client.getMission(missionId), () => false);
}

export function useMissionReport(client: MissionClient, missionId: string): AsyncResource<MissionReportResponse> {
  return useAsyncResource(missionId, () => client.getReport(missionId), () => false);
}

export function useMissionEvidence(
  client: MissionClient,
  missionId: string,
): AsyncResource<readonly MissionEvidenceItem[]> {
  return useAsyncResource(
    missionId,
    async () => (await client.listEvidence(missionId)).evidence,
    (items) => items.length === 0,
  );
}

export interface TimelineData {
  readonly events: readonly MissionEvent[];
  readonly hasMore: boolean;
}

export interface MissionTimelineResource extends AsyncResource<TimelineData> {
  readonly loadMore: () => void;
  readonly loadingMore: boolean;
  readonly loadMoreError: string | null;
}

/** Loads events by `sequence` ascending; `loadMore` fetches the next page with `after_sequence`. */
export function useMissionEvents(
  client: MissionClient,
  missionId: string,
  pageSize?: number,
): MissionTimelineResource {
  const limit = clampEventLimit(pageSize);
  const first = useAsyncResource<TimelineData>(
    `${missionId}:${limit}`,
    async () => {
      const page = await client.listEvents(missionId, { afterSequence: 0, limit });
      return { events: orderEvents(page.events), hasMore: page.events.length >= limit };
    },
    (data) => data.events.length === 0,
  );
  const [extra, setExtra] = useState<TimelineData | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const firstData = first.state.status === "success" ? first.state.data : null;

  useEffect(() => {
    setExtra(null);
    setLoadMoreError(null);
  }, [firstData]);

  const current = extra ?? firstData;
  const loadMore = useCallback(() => {
    if (current === null || !current.hasMore || loadingMore) return;
    setLoadingMore(true);
    setLoadMoreError(null);
    client
      .listEvents(missionId, { afterSequence: lastSequence(current.events), limit })
      .then((page) => {
        setExtra({
          events: appendEvents(current.events, page.events),
          hasMore: page.events.length >= limit,
        });
      })
      .catch((error: unknown) => {
        const failure = toErrorState(error);
        setLoadMoreError(
          `${failure.message}${failure.code === undefined ? "" : ` (${failure.code}`}${
            failure.correlationId === undefined ? "" : `, correlation ${failure.correlationId}`
          }${failure.code === undefined ? "" : ")"}`,
        );
      })
      .finally(() => setLoadingMore(false));
  }, [client, current, limit, loadingMore, missionId]);

  const state: AsyncState<TimelineData> =
    first.state.status === "success" && current !== null ? { status: "success", data: current } : first.state;
  return { state, retry: first.retry, loadMore, loadingMore, loadMoreError };
}
