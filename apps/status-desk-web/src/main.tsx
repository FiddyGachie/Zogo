import React from "react";
import ReactDOM from "react-dom/client";

function App(): React.ReactElement {
  const [state, setState] = React.useState<"loading" | "success" | "error">("loading");
  React.useEffect(() => {
    const timer = window.setTimeout(() => setState("success"), 100);
    return () => window.clearTimeout(timer);
  }, []);
  if (state === "loading") return <main><p role="status">Loading Status Desk…</p></main>;
  if (state === "error") return <main><p role="alert">Status Desk could not load. Correlation ID unavailable.</p></main>;
  return (
    <main>
      <h1>Status Desk</h1>
      <p>Component status and approved notice publishing.</p>
      <section aria-labelledby="components-heading">
        <h2 id="components-heading">Components</h2>
        <ul><li>API — operational</li><li>Worker — operational</li><li>Database — operational</li></ul>
      </section>
    </main>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>,
);
