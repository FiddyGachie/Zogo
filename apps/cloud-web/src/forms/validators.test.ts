import { describe, expect, it } from "vitest";
import {
  TOKEN_PREFIXES,
  TOKEN_PREFIX_MESSAGE,
  validateAttestation,
  validateCredentialRef,
  validateFullName,
  validateGeneratedAt,
  validateProviderInstance,
  validateRef,
  validateScanFileSize,
} from "./validators";

describe("validateFullName", () => {
  it.each(["octo-org/service-api", "a/b", "Owner1/repo.name_x-y"])("accepts github %s", (value) => {
    expect(validateFullName("github", value)).toBeNull();
    expect(validateFullName("local_fixture", value)).toBeNull();
  });

  it.each(["", "owner", "a/b/c", "-owner/repo", "owner/repo.git", "owner/..", "own er/repo", "owner/re%po", "o\\w/r", "a/"])(
    "rejects github %j",
    (value) => {
      expect(validateFullName("github", value)).not.toBeNull();
    },
  );

  it("rejects a github owner longer than 39 characters", () => {
    expect(validateFullName("github", `${"a".repeat(40)}/repo`)).not.toBeNull();
    expect(validateFullName("github", `${"a".repeat(39)}/repo`)).toBeNull();
  });

  it("accepts gitlab names with 2 to 21 segments", () => {
    expect(validateFullName("gitlab", "group/project")).toBeNull();
    expect(validateFullName("gitlab", "g/sub/sub2/project")).toBeNull();
    expect(validateFullName("gitlab", Array.from({ length: 21 }, () => "a").join("/"))).toBeNull();
  });

  it.each(["project", "g/p.git", "g/p.atom", "g/p.", "g//p", Array.from({ length: 22 }, () => "a").join("/")])(
    "rejects gitlab %j",
    (value) => {
      expect(validateFullName("gitlab", value)).not.toBeNull();
    },
  );

  it("rejects a gitlab name over 512 characters", () => {
    expect(validateFullName("gitlab", `${"a".repeat(100)}/${"b".repeat(100)}/${"c".repeat(100)}/${"d".repeat(100)}/${"e".repeat(100)}/${"f".repeat(100)}`)).not.toBeNull();
  });

  it("requires local/{name} for local_checkout", () => {
    expect(validateFullName("local_checkout", "local/zogo")).toBeNull();
    expect(validateFullName("local_checkout", "owner/zogo")).not.toBeNull();
    expect(validateFullName("local_checkout", "local/a/b")).not.toBeNull();
  });

  it("reports an empty value as required and never echoes the input", () => {
    expect(validateFullName("github", "")?.code).toBe("required");
    expect(validateFullName("github", "secret value!")?.message).not.toContain("secret");
  });
});

describe("validateCredentialRef", () => {
  it.each(["GITHUB_TOKEN", "ABC", "A1_B2", `A${"B".repeat(63)}`])("accepts %s", (value) => {
    expect(validateCredentialRef(value)).toBeNull();
  });

  it.each(["", "AB", "github_token", "1ABC", "_ABC", "ABC-DEF", "ABC DEF", `A${"B".repeat(64)}`])("rejects %j", (value) => {
    expect(validateCredentialRef(value)).not.toBeNull();
  });
});

describe("token-prefix rejection", () => {
  it.each(TOKEN_PREFIXES)("rejects %s, tells the user what to do and asks to clear the field", (prefix) => {
    const result = validateCredentialRef(`${prefix}abcdefghijklmnop`);
    expect(result?.code).toBe("token_prefix");
    expect(result?.clearField).toBe(true);
    expect(result?.message).toBe(TOKEN_PREFIX_MESSAGE);
    expect(result?.message).toMatch(/server environment variable/);
    expect(result?.message).toMatch(/only the variable's name/);
    expect(result?.message).not.toContain(prefix);
  });

  it("rejects regardless of case and surrounding space", () => {
    expect(validateCredentialRef("  GHP_abc")?.code).toBe("token_prefix");
    expect(validateCredentialRef("GLPAT-abc")?.code).toBe("token_prefix");
  });

  it("does not ask to clear for an ordinary format error", () => {
    expect(validateCredentialRef("bad name")?.clearField).toBe(false);
  });
});

describe("other validators", () => {
  it("checks the file size against max_scan_bytes", () => {
    expect(validateScanFileSize(10, 10)).toBeNull();
    expect(validateScanFileSize(11, 10)?.code).toBe("file_too_large");
    expect(validateScanFileSize(0, 10)?.code).toBe("empty_file");
    expect(validateScanFileSize(2 * 1024 * 1024, 1024 * 1024)?.message).toContain("1 MiB");
  });

  it("validates ref (empty allowed)", () => {
    expect(validateRef("")).toBeNull();
    expect(validateRef("feature/x-1.2")).toBeNull();
    for (const bad of ["/x", "-x", "x/", "x.lock", "a..b", "a//b", "a@{b", "a b"]) {
      expect(validateRef(bad)).not.toBeNull();
    }
  });

  it("requires the attestation and a listed instance", () => {
    expect(validateAttestation(true)).toBeNull();
    expect(validateAttestation(false)).not.toBeNull();
    expect(validateProviderInstance("gitlab-com", ["gitlab-com", "corp"])).toBeNull();
    expect(validateProviderInstance("evil", ["gitlab-com"])).not.toBeNull();
  });

  it("validates generated_at as a zoned timestamp", () => {
    expect(validateGeneratedAt("")).toBeNull();
    expect(validateGeneratedAt("2025-01-31T09:30:00Z")).toBeNull();
    expect(validateGeneratedAt("2025-01-31T09:30:00+02:00")).toBeNull();
    expect(validateGeneratedAt("2025-01-31")).not.toBeNull();
    expect(validateGeneratedAt("2025-13-31T09:30:00Z")).not.toBeNull();
  });
});
