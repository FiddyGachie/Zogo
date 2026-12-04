import "@zogo/ui/styles.css";
import "@zogo/ui/zogo.css";
import "./portal.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App, ConfigError } from "./App";
import { PortalConfigError, loadPortalConfig } from "./config";

const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");

// Validate the configuration once at startup. A bad URL renders a visible error and never a
// half-working page with a broken link.
let content;
try {
  content = <App config={loadPortalConfig(import.meta.env)} />;
} catch (error) {
  if (!(error instanceof PortalConfigError)) throw error;
  content = <ConfigError message={error.message} />;
}

createRoot(container).render(<StrictMode>{content}</StrictMode>);
