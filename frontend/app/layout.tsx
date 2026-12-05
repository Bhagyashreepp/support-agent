import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Acme Cloud · AI Support",
  description: "Grounded, observable customer support",
};
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
