import type { ReactNode } from "react";

import { AppShell } from "@/components/layout/app-shell";
import { WarmupBanner } from "@/components/layout/warmup-banner";

export default function DashboardLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <WarmupBanner />
      <AppShell>{children}</AppShell>
    </>
  );
}
