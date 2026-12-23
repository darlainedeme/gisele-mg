import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { readerOn } from "./workingNotes";
// the Source family, served from the app's own host (UX v2 s9; no third-party font host)
import "@fontsource/source-serif-4/latin-500.css";
import "@fontsource/source-serif-4/latin-600.css";
import "@fontsource/source-serif-4/latin-700.css";
import "@fontsource/source-sans-3/latin-400.css";
import "@fontsource/source-sans-3/latin-500.css";
import "@fontsource/source-sans-3/latin-600.css";
import "@fontsource/source-code-pro/latin-400.css";
import "@fontsource/source-code-pro/latin-500.css";
import "./styles.css";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
// reader mode, unless this browser shows the working notes
readerOn();
