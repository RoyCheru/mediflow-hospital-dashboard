import type { QueryClient } from "@tanstack/react-query";
import { hospitalTodayIso } from "@/lib/format";
import type { NoShowOverrideTarget } from "@/types/api";

export const OVERRIDE_REASON_MIN = 10;

/** Same hospital day as today; the server decides, this only hides what it would refuse. */
export function isHospitalToday(iso: string | null | undefined): boolean {
  if (!iso) return false;
  return hospitalTodayIso(new Date(iso)) === hospitalTodayIso();
}

/**
 * Who may override a no-show, mirroring the server (APT-13): reception and admin
 * check a patient in on the appointment's own day; only admin restores it to
 * scheduled (any date).
 */
export function overrideTargets(
  role: string | undefined,
  when: string | null | undefined,
): NoShowOverrideTarget[] {
  const today = isHospitalToday(when);
  if (role === "ADMIN") return today ? ["CHECKED_IN", "SCHEDULED"] : ["SCHEDULED"];
  if (role === "RECEPTIONIST") return today ? ["CHECKED_IN"] : [];
  return [];
}

/** Every list and count an override changes. */
export function invalidateAppointmentViews(queryClient: QueryClient) {
  for (const root of ["admin", "frontdesk", "reception", "clinical", "doctor", "appointments"]) {
    void queryClient.invalidateQueries({ queryKey: [root] });
  }
}
