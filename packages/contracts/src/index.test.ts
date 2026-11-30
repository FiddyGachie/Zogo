import { describe, expect, it } from "vitest";
import {
  AppListSchema,
  ErrorEnvelopeSchema,
  HealthResponseSchema,
  MeResponseSchema,
  ReadyResponseSchema,
  sameIdentity,
} from "./index";

const me = {
  issuer: "zogo-local",
  subject: "alice",
  tenant_id: "00000000-0000-0000-0000-000000000001",
  tenant_name: "tenant_alpha",
  role: "owner",
  apps: ["cloud", "home"],
};

const envelope = {
  error: {
    code: "validation_error",
    message: "Invalid request",
    correlation_id: "abcdef123456",
    details: [{ loc: ["query", "limit"], msg: "too large" }],
  },
};

describe("contract schemas", () => {
  it("round-trips /me and requires issuer", () => {
    expect(MeResponseSchema.parse(JSON.parse(JSON.stringify(me)))).toEqual(me);
    const { issuer: _issuer, ...withoutIssuer } = me;
    expect(MeResponseSchema.safeParse(withoutIssuer).success).toBe(false);
  });

  it("rejects unknown fields like the strict Pydantic models", () => {
    expect(MeResponseSchema.safeParse({ ...me, extra: 1 }).success).toBe(false);
    expect(ErrorEnvelopeSchema.safeParse({ ...envelope, extra: 1 }).success).toBe(false);
  });

  it("round-trips the Error_Envelope and rejects a missing correlation_id", () => {
    expect(ErrorEnvelopeSchema.parse(JSON.parse(JSON.stringify(envelope)))).toEqual(envelope);
    const { correlation_id: _c, ...rest } = envelope.error;
    expect(ErrorEnvelopeSchema.safeParse({ error: rest }).success).toBe(false);
  });

  it("parses /health, /ready and /apps bodies", () => {
    expect(HealthResponseSchema.safeParse({ status: "ok" }).success).toBe(true);
    expect(HealthResponseSchema.safeParse({ status: "up" }).success).toBe(false);
    const ready = {
      status: "not_ready",
      checks: { database: "fail", migrations: "ok", apps: "ok" },
    };
    expect(ReadyResponseSchema.parse(ready)).toEqual(ready);
    expect(
      ReadyResponseSchema.safeParse({ ...ready, checks: { ...ready.checks, apps: "maybe" } }).success,
    ).toBe(false);
    expect(
      AppListSchema.safeParse([{ app_id: "cloud", display_name: "ZOGO Cloud", manifest_version: 1 }])
        .success,
    ).toBe(true);
    expect(AppListSchema.safeParse([{ app_id: "cloud" }]).success).toBe(false);
  });
});

describe("sameIdentity", () => {
  it("treats the same subject under different issuers as different identities", () => {
    expect(sameIdentity({ issuer: "a", subject: "alice" }, { issuer: "b", subject: "alice" })).toBe(
      false,
    );
    expect(sameIdentity({ issuer: "a", subject: "alice" }, { issuer: "a", subject: "alice" })).toBe(
      true,
    );
    expect(sameIdentity({ issuer: "a", subject: "alice" }, { issuer: "a", subject: "bob" })).toBe(
      false,
    );
  });
});
