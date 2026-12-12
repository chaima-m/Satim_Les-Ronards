import { createRoot } from "react-dom/client";
import { RouterProvider } from "@tanstack/react-router";

import { getRouter } from "./router";
import "./styles.css";

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("Native app root element is missing.");
}

createRoot(rootElement).render(<RouterProvider router={getRouter()} />);
