import { ZogoApp, parseZogoEnv } from "@zogo/ui";
import "@zogo/ui/styles.css";
import "@zogo/ui/zogo.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { StatusDeskPages } from "./App";
import { STATUS_DESK_NAVIGATION } from "./navigation";
import "./app.css";

const config = parseZogoEnv(import.meta.env);
const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");

createRoot(container).render(
  <StrictMode>
    <ZogoApp
      config={config}
      brand="ZOGO Status Desk"
      navigation={STATUS_DESK_NAVIGATION}
      footer={<p>Notices are published only after approval and verified by read-back.</p>}
    >
      <StatusDeskPages />
    </ZogoApp>
  </StrictMode>,
);
