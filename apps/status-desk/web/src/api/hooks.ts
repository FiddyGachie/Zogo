import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiRequest, useApiClient, useSession } from "@zogo/ui";
import {
  COMPONENTS_PATH,
  PUBLISH_MISSION_TYPE,
  noticeObjective,
  parseComponents,
  parseCreatedMissionId,
  parseMission,
} from "../domain/statusDesk";

/** Tenant and app are never passed here: the shared client sends the selected tenant header only. */
export function useComponents() {
  const client = useApiClient();
  const session = useSession();
  return useQuery({
    queryKey: ["status-desk", "components", session.subject, session.tenantId ?? null],
    queryFn: () => client.request(COMPONENTS_PATH, { parse: parseComponents }),
  });
}

export function useMission(missionId: string | null) {
  const client = useApiClient();
  const session = useSession();
  return useQuery({
    queryKey: ["status-desk", "mission", session.subject, session.tenantId ?? null, missionId],
    queryFn: () => client.request(`/missions/${encodeURIComponent(missionId ?? "")}`, { parse: parseMission }),
    enabled: missionId !== null,
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state === "queued" || state === "planning" || state === "running" || state === "verifying" ? 3000 : false;
    },
  });
}

/** Creates a notice-publishing mission with an idempotency key so retries do not duplicate it. */
export function usePublishNotice() {
  const session = useSession();
  const { config, auth, fetchImpl, tenantId, reportApiError } = session;
  return useMutation({
    mutationFn: async (body: string): Promise<string> => {
      try {
        return await apiRequest({
          config: fetchImpl === undefined ? { baseUrl: config.baseUrl, auth } : { baseUrl: config.baseUrl, auth, fetchImpl },
          tenantId,
          path: "/missions",
          method: "POST",
          headers: { "X-Zogo-App": config.appId, "Idempotency-Key": crypto.randomUUID() },
          body: { mission_type: PUBLISH_MISSION_TYPE, objective: noticeObjective(body), inputs: { body } },
          parse: parseCreatedMissionId,
        });
      } catch (error) {
        reportApiError(error);
        throw error;
      }
    },
  });
}

export function useApprovalDecision(missionId: string) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { approvalId: string; decision: "approve" | "deny"; rationale: string }) =>
      client.request(`/approvals/${encodeURIComponent(input.approvalId)}/decision`, {
        method: "POST",
        body: { decision: input.decision, rationale: input.rationale },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["status-desk", "mission"], exact: false }).then(() => undefined),
    meta: { missionId },
  });
}
