import type { ReactNode } from "react";
import { cn } from "../utils/cn";

export function DisclosureButton({
  sectionId,
  open,
  onToggle,
  className,
  children,
}: {
  sectionId: string;
  open: boolean;
  onToggle: (id: string) => void;
  className?: string;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-expanded={open}
      data-testid="section-toggle"
      data-section-id={sectionId}
      onClick={() => onToggle(sectionId)}
      className={cn(
        "inline-flex min-h-6 min-w-6 items-center gap-2 rounded-control-md py-1 text-left text-body hover:text-strong active:text-muted transition-colors lm-focus-ring",
        className,
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "inline-block text-subtle transition-transform motion-reduce:transition-none",
          open && "rotate-90",
        )}
      >
        ▸
      </span>
      {children}
    </button>
  );
}
