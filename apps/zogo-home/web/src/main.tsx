import "@zogo/ui/styles.css";
import "@zogo/ui/zogo.css";
import "./home.css";
import { ZogoApp, parseZogoEnv } from "@zogo/ui";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HomeRoutes } from "./App";
import { HOME_NAVIGATION } from "./navigation";
import { Footer } from "./simulation";

const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");

createRoot(container).render(
  <StrictMode>
    <ZogoApp config={parseZogoEnv(import.meta.env)} brand="ZOGO Home" navigation={HOME_NAVIGATION} footer={<Footer />}>
      <HomeRoutes />
    </ZogoApp>
  </StrictMode>,
);
