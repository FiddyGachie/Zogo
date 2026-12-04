import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import type { MeResponse } from "@zogo/contracts";
import { fetchMe, type ApiConfig, type ApiError } from "./api";

/** TanStack Query hook for `GET /api/v1/me`. Retries are off so error states render at once. */
export function useMe(config: ApiConfig, tenantId: string | undefined): UseQueryResult<MeResponse, ApiError> {
  return useQuery<MeResponse, ApiError>({
    queryKey: ["me", config.baseUrl, tenantId ?? null],
    queryFn: () => fetchMe(config, tenantId),
    retry: false,
    refetchOnWindowFocus: false,
  });
}
