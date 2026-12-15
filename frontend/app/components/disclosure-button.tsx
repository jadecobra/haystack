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
      className={cn("inline-flex items-center gap-2 text-left hover:text-white", className)}
    >
      <span
        aria-hidden="true"
        className={cn("inline-block text-zinc-500 transition-transform", open && "rotate-90")}
      >
        ▸
      </span>
      {children}
    </button>
  );
}
