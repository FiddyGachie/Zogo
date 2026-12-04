import { Routes, ZogoApp, parseZogoEnv } from "@zogo/ui";
import "@zogo/ui/styles.css";
import "@zogo/ui/zogo.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./cloud.css";
import { CLOUD_NAVIGATION } from "./components/Frame";
import { CLOUD_ROUTES, NotFoundPage } from "./routes";

const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");

createRoot(container).render(
  <StrictMode>
    <ZogoApp
      config={parseZogoEnv(import.meta.env)}
      brand="ZOGO Cloud"
      navigation={CLOUD_NAVIGATION}
      // Build-time constant: false in production builds unless VITE_ZOGO_SAMPLE_WORKSPACE=1.
      sampleWorkspace={{ allowed: __ZOGO_SAMPLE_WORKSPACE__ }}
      footer={<p>ZOGO Cloud reads imported scan files. Scope and methodology are stated at the top of each page.</p>}
    >
      <Routes routes={CLOUD_ROUTES} notFound={<NotFoundPage />} />
    </ZogoApp>
  </StrictMode>,
);
