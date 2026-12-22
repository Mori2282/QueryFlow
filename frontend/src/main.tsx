import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import { MotionProvider } from "./app/motion";
import { prepareStartup } from "./app/startup";
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/motion.css";
import "./styles/ui.css";
import "./styles/shell.css";
import "./styles/core-screens.css";
import "./styles/discovery.css";
import "./styles/schema.css";
import "./styles/appearance.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { networkMode: "always", retry: false },
    mutations: { networkMode: "always" },
  },
});

const rootElement = document.querySelector("#root");

if (rootElement === null) {
  throw new Error("Missing application root element");
}

prepareStartup();

createRoot(rootElement).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <MotionProvider>
        <App />
      </MotionProvider>
    </QueryClientProvider>
  </StrictMode>,
);
