/**
 * DEVELOPMENT ONLY. Mirrors `platform_core.seed.constants` (TENANTS and MEMBERSHIPS).
 * These identities exist only in the local/test seed and are accepted by the API only
 * when it runs with Local_Test_Auth (`Bearer test:<subject>`). They are public demo data,
 * not credentials. Keep this file equal to the Python seed; the SignInPage never shows
 * them when `VITE_ZOGO_AUTH_MODE=oidc`.
 */
export interface SeedTenantOption {
  readonly id: string;
  readonly name: string;
}

export interface SeedMembershipOption extends SeedTenantOption {
  readonly role: string;
}

export interface SeedIdentity {
  readonly subject: string;
  readonly displayName: string;
  readonly memberships: readonly SeedMembershipOption[];
}

const ALPHA: SeedTenantOption = { id: "00000000-0000-4000-8000-00000000a001", name: "tenant_alpha" };
const BETA: SeedTenantOption = { id: "00000000-0000-4000-8000-00000000b001", name: "tenant_beta" };

export const SEEDED_IDENTITIES: readonly SeedIdentity[] = [
  { subject: "alice", displayName: "Alice", memberships: [{ ...ALPHA, role: "owner" }] },
  { subject: "bob", displayName: "Bob", memberships: [{ ...ALPHA, role: "member" }] },
  { subject: "carol", displayName: "Carol", memberships: [{ ...BETA, role: "owner" }] },
  {
    subject: "dave",
    displayName: "Dave",
    memberships: [
      { ...ALPHA, role: "member" },
      { ...BETA, role: "member" },
    ],
  },
];

export function findSeedIdentity(subject: string): SeedIdentity | undefined {
  return SEEDED_IDENTITIES.find((identity) => identity.subject === subject);
}
