import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

type Tone = "info" | "success" | "warning" | "danger";

const styles: Record<Tone, { box: string; Icon: typeof Info }> = {
  info: { box: "border-primary/20 bg-primary-soft text-ink", Icon: Info },
  success: { box: "border-success/20 bg-success-soft text-ink", Icon: CheckCircle2 },
  warning: { box: "border-sev-medium/20 bg-warning-soft text-ink", Icon: AlertTriangle },
  danger: { box: "border-sev-high/20 bg-danger-soft text-ink", Icon: XCircle },
};

export function Notice({
  tone = "info",
  title,
  children,
  className,
}: {
  tone?: Tone;
  title?: string;
  children?: ReactNode;
  className?: string;
}) {
  const { box, Icon } = styles[tone];
  return (
    <div role="status" className={cn("flex gap-3 rounded-card border px-4 py-3 text-sm", box, className)}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0 leading-6">
        {title ? <p className="font-medium">{title}</p> : null}
        {children ? <div className="text-ink-muted">{children}</div> : null}
      </div>
    </div>
  );
}
