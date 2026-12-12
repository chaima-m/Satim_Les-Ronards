import { createFileRoute } from "@tanstack/react-router";
import { SatimApp } from "@/components/satim/SatimApp";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "SATIM Transaction Forecast" },
      { name: "description", content: "Monitor and forecast electronic payment transaction volumes in Algeria." },
      { property: "og:title", content: "SATIM Transaction Forecast" },
      { property: "og:description", content: "Monitor and forecast electronic payment transaction volumes in Algeria." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: SatimApp,
});
