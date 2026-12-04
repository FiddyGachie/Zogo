import { ApiError } from "@zogo/ui";
import { describe, expect, it } from "vitest";
import { mapFormFailure } from "./errors";

const FIELDS = ["full_name", "credential_ref", "provider_instance", "read_only_attestation"];

function apiError(status: number, code: string, details: Record<string, unknown>[]): ApiError {
  return new ApiError(status, "Request validation failed", {
    code,
    message: "Request validation failed",
    correlation_id: "corr-1",
    details,
  });
}

describe("mapFormFailure", () => {
  it("maps validation details to fields by the last loc element", () => {
    const result = mapFormFailure(
      apiError(422, "validation_error", [
        { loc: ["body", "full_name"], msg: "Invalid value" },
        { loc: ["body", "credential_ref"], msg: "Invalid value" },
        { loc: ["body", "unknown_field"], msg: "ignored" },
      ]),
      FIELDS,
    );
    expect(result.fields).toEqual({ full_name: "Invalid value", credential_ref: "Invalid value" });
    expect(result.code).toBe("validation_error");
    expect(result.correlationId).toBe("corr-1");
  });

  it("keeps the first message per field and tolerates malformed details", () => {
    const result = mapFormFailure(
      apiError(422, "validation_error", [{ loc: [], msg: "x" }, { loc: ["body", "full_name"] }, { loc: ["body", "full_name"], msg: "later" }]),
      FIELDS,
    );
    expect(result.fields).toEqual({ full_name: "This value was not accepted." });
  });

  it("collects scan_import_invalid paths and reasons only", () => {
    const result = mapFormFailure(
      apiError(422, "scan_import_invalid", [{ path: "runs[0].results[7]", reason: "missing ruleId", value: "SECRET" }]),
      FIELDS,
    );
    expect(result.scanDetails).toEqual([{ path: "runs[0].results[7]", reason: "missing ruleId" }]);
    expect(JSON.stringify(result)).not.toContain("SECRET");
  });

  it("collects scope names for credential_write_scope_detected", () => {
    const result = mapFormFailure(
      apiError(422, "credential_write_scope_detected", [{ scope: "repo" }, { scopes: ["write:packages", 4] }]),
      FIELDS,
    );
    expect(result.scopes).toEqual(["repo", "write:packages"]);
  });

  it("handles non-envelope and non-API errors without leaking text", () => {
    expect(mapFormFailure(new ApiError(502, "The request failed.", null), FIELDS).code).toBe("http_502");
    const other = mapFormFailure(new Error("boom with details"), FIELDS);
    expect(other.code).toBe("request_failed");
    expect(other.message).toBe("The request failed.");
  });
});
