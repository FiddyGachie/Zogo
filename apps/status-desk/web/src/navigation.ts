import type { ShellNavigation } from "@zogo/ui";

/** Status Desk's real routes. The icon map is recorded in docs/design/cloud-ux-rationale.md. */
export const STATUS_DESK_NAVIGATION: ShellNavigation = {
  label: "Status Desk sections",
  items: [
    { to: "/", label: "Components", icon: "dashboard", mobilePrimary: true },
    { to: "/notices", label: "Notices", icon: "campaign", mobilePrimary: true },
    { to: "/missions", label: "Missions", icon: "terminal", mobilePrimary: true },
  ],
};
