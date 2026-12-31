"use client";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/** A title that opens a short explanation. */
export function ExplainTitle({
  label,
  unit,
  explanation,
  className,
}: {
  label: string;
  unit?: string;
  explanation: string;
  className?: string;
}) {
  return (
    <Popover>
      <PopoverTrigger
        type="button"
        className={`cursor-pointer text-left underline decoration-dotted underline-offset-4 hover:text-foreground ${className ?? ""}`}
        aria-label={`${label} explanation`}
      >
        {label}
        {unit && <span className="text-xs"> ({unit})</span>}
      </PopoverTrigger>
      <PopoverContent>
        <p className="font-medium">{label}</p>
        <p className="mt-1 text-muted-foreground">{explanation}</p>
      </PopoverContent>
    </Popover>
  );
}
