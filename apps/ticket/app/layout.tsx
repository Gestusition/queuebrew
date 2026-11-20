import "./globals.css";
import "@queuebrew/shared/base.css";
import type { Metadata } from "next";
import { ServiceWorker } from "@queuebrew/shared/ServiceWorker";

export const metadata: Metadata = {
  title: "QueueBrew Ticket",
  description: "Take a cafeteria queue ticket and follow its status.",
  manifest: "/manifest.webmanifest",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body><ServiceWorker />{children}</body>
    </html>
  );
}
