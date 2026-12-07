import { api } from "@/lib/api/client";
import type {
  Appointment,
  AppointmentSettings,
  AppointmentStatusChange,
  NoShowOverrideTarget,
} from "@/types/api";

/** APT-12 / APT-13: automatic no-show, overrides and the status timeline. */
export const appointmentRuleKeys = {
  settings: ["admin", "appointment-settings"] as const,
  history: (appointmentId: string) => ["appointments", "status-history", appointmentId] as const,
};

export function overrideNoShow(
  appointmentId: string,
  body: { target_status: NoShowOverrideTarget; reason: string },
) {
  return api.post<Appointment>(`/appointments/${appointmentId}/no-show-override`, body);
}

export function getStatusHistory(appointmentId: string) {
  return api.get<{ items: AppointmentStatusChange[] }>(
    `/appointments/${appointmentId}/status-history`,
  );
}

export function getAppointmentSettings() {
  return api.get<AppointmentSettings>("/admin/appointment-settings");
}

export function updateAppointmentSettings(body: Partial<AppointmentSettings>) {
  return api.patch<AppointmentSettings>("/admin/appointment-settings", body);
}
