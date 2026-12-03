import type { ShellNavigation } from "@zogo/ui";

/**
 * Section navigation. Home serves only one list route ("/"). Households and incidents are
 * detail routes that need an ID, so they cannot be nav targets. The icon map is recorded in
 * docs/design/cloud-ux-rationale.md.
 */
export const HOME_NAVIGATION: ShellNavigation = {
  label: "Home sections",
  items: [{ to: "/", label: "Households", icon: "home", mobilePrimary: true }],
};
