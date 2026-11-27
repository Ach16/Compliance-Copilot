import type { Metadata } from "next";
import "./globals.css";
import { PersonaProvider } from "@/lib/persona";

export const metadata: Metadata = {
  title: "VigilantAI",
  description: "Regulatory Intelligence & Governance",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="font-sans bg-[#020617] text-white min-h-screen antialiased">
        <PersonaProvider>{children}</PersonaProvider>
      </body>
    </html>
  );
}
