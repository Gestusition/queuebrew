import "./globals.css";
import "@queuebrew/shared/base.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "QueueBrew Staff",
  description: "Record cafeteria register payments.",
  manifest: "/manifest.webmanifest",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
