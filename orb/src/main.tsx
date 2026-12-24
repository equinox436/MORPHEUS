import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

// No StrictMode: mic capture and shortcut registration are real side effects.
createRoot(document.getElementById("root")!).render(<App />);
