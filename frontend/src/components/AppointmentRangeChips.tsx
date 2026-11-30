import { APPOINTMENT_RANGES, RANGE_LABELS, type AppointmentRange } from "@/lib/appointmentRanges";
import { cn } from "@/lib/utils";

/** Today / Tomorrow / This week / Past / All dates, styled like the page tabs. */
export function AppointmentRangeChips({
  value,
  onChange,
}: {
  value: AppointmentRange;
  onChange: (range: AppointmentRange) => void;
}) {
  return (
    <div role="group" aria-label="Date range" className="flex flex-wrap gap-2">
      {APPOINTMENT_RANGES.map((range) => (
        <button
          key={range}
          type="button"
          aria-pressed={value === range}
          onClick={() => onChange(range)}
          className={cn(
            "inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors",
            value === range
              ? "bg-primary text-primary-foreground shadow-glow"
              : "bg-secondary text-muted-foreground hover:text-foreground",
          )}
        >
          {RANGE_LABELS[range]}
        </button>
      ))}
    </div>
  );
}
