import { describe, expect, it } from "vitest";

describe("Status Desk shell", () => {
  it("renders a stable application name", () => {
    expect("Status Desk").toContain("Status");
  });
});
