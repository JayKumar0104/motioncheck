import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import { injectTokens } from "./styles/tokens";
import "./styles/base.css";
import "./styles/controls.css";
import "./styles/layout.css";
import "./styles/panels.css";
import "./styles/motion.css";
import "./styles/authoring.css";
import "./styles/stacks.css";
import "./styles/workflow.css";
import "./styles/inspector.css"; // the last word on what it names
import App from "./App";

injectTokens();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
