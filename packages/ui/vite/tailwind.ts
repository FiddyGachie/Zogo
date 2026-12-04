import tailwindcss from "@tailwindcss/vite";

/** Tailwind v4 Vite plugins shared by every ZOGO app. Add to `plugins` after `react()`. */
export function zogoTailwind(): ReturnType<typeof tailwindcss> {
  return tailwindcss();
}

/**
 * Build options the Tailwind/Inter setup relies on. The CSP has no `data:` in font-src (it falls back
 * to default-src 'self'), so fonts must stay separate files: never inline assets.
 */
export const zogoBuildAssets = { assetsInlineLimit: 0 } as const;
