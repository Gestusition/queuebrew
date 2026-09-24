import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "QueueBrew — cafeteria operations",
  description: "Live cafeteria queue monitoring and capacity planning.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
