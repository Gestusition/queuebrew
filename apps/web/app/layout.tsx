import type { Metadata } from "next";
import { ServiceWorker } from "./service-worker";
import "./globals.css";

export const metadata: Metadata = {
  title: "QueueBrew — cafeteria operations",
  description: "Live cafeteria queue monitoring and capacity planning.",
  manifest: "/manifest.webmanifest",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body><ServiceWorker />{children}</body>
    </html>
  );
}
