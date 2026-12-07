import { api } from "@/lib/api/client";
import type {
  Appointment,
  Department,
  Doctor,
  ListParams,
  Paginated,
  Patient,
  PatientBrief,
  Service,
  StaffUser,
} from "@/types/api";

export const managementKeys = {
  patients: (params?: ListParams) => ["admin", "patients", params] as const,
  patient: (id: string) => ["admin", "patient", id] as const,
  users: (params?: ListParams) => ["admin", "users", params] as const,
  departments: ["admin", "departments"] as const,
  services: (params?: ListParams) => ["admin", "services", params] as const,
  doctors: (params?: ListParams) => ["admin", "doctors", params] as const,
  appointments: (params?: ListParams) => ["admin", "appointments", params] as const,
  appointment: (id: string) => ["admin", "appointment", id] as const,
};

export function listPatients(params?: ListParams) {
  return api.get<Paginated<PatientBrief>>("/patients", params);
}

/** Possible existing records for a new registration (name + date of birth, or phone). */
export function findDuplicatePatients(params: {
  first_name?: string;
  last_name?: string;
  date_of_birth?: string;
  phone?: string;
}) {
  return api.get<{ items: PatientBrief[] }>("/patients/duplicates", params);
}

export type RegisterPatientResult = Patient & { potential_duplicates: PatientBrief[] };

export function getPatient(id: string) {
  return api.get<Patient>(`/patients/${id}`);
}

export function getPatientTimeline(id: string) {
  return api.get<{ items: import("@/types/api").TimelineEvent[] }>(`/patients/${id}/timeline`);
}

export function updatePatient(id: string, body: Record<string, unknown>) {
  return api.patch<Patient>(`/patients/${id}`, body);
}

/** With an idempotency key, a double-submitted registration creates one patient. */
export function createPatient(body: Record<string, unknown>, idempotencyKey?: string) {
  return idempotencyKey
    ? api.postIdempotent<RegisterPatientResult>("/patients", body, idempotencyKey)
    : api.post<RegisterPatientResult>("/patients", body);
}

export function listUsers(params?: ListParams) {
  return api.get<Paginated<StaffUser>>("/admin/users", params);
}

export function createUser(body: Record<string, unknown>) {
  return api.post<StaffUser>("/admin/users", body);
}

export function updateUser(id: string, body: Record<string, unknown>) {
  return api.patch<StaffUser>(`/admin/users/${id}`, body);
}

export function listDepartments() {
  return api.get<{ items: Department[] }>("/departments");
}

export function createDepartment(body: Record<string, unknown>) {
  return api.post<Department>("/admin/departments", body);
}

export function updateDepartment(id: string, body: Record<string, unknown>) {
  return api.patch<Department>(`/admin/departments/${id}`, body);
}

export function listServices(params?: ListParams) {
  return api.get<{ items: Service[] }>("/services", params);
}

export function createService(body: Record<string, unknown>) {
  return api.post<Service>("/admin/services", body);
}

export function updateService(id: string, body: Record<string, unknown>) {
  return api.patch<Service>(`/admin/services/${id}`, body);
}

export function addServicePrice(id: string, body: { amount_minor: number; reason: string }) {
  return api.post(`/admin/services/${id}/prices`, body);
}

export function listDoctors(params?: ListParams) {
  return api.get<{ items: Doctor[] }>("/doctors", params);
}

export type AvailabilitySlot = {
  start: string;
  end: string;
  available: boolean;
};

export function getAvailability(doctorId: string, date: string) {
  return api.get<{ doctor_id: string; date: string; slots: AvailabilitySlot[] }>("/availability", {
    doctor_id: doctorId,
    date,
  });
}

export function updateDoctor(id: string, body: Record<string, unknown>) {
  return api.patch<Doctor>(`/admin/doctors/${id}`, body);
}

export function listAppointments(params?: ListParams) {
  return api.get<Paginated<Appointment>>("/appointments", params);
}

export function getAppointment(id: string) {
  return api.get<Appointment>(`/appointments/${id}`);
}

export function updateAppointment(id: string, body: Record<string, unknown>) {
  return api.patch<Appointment>(`/appointments/${id}`, body);
}

export function createAppointment(body: Record<string, unknown>, idempotencyKey?: string) {
  return idempotencyKey
    ? api.postIdempotent<Appointment>("/appointments", body, idempotencyKey)
    : api.post<Appointment>("/appointments", body);
}

export type WalkInResult = Appointment & {
  queue_position: number | null;
  potential_duplicates: PatientBrief[];
};

export function createWalkIn(body: Record<string, unknown>, idempotencyKey?: string) {
  return idempotencyKey
    ? api.postIdempotent<WalkInResult>("/appointments/walk-in", body, idempotencyKey)
    : api.post<WalkInResult>("/appointments/walk-in", body);
}

export function checkInAppointment(id: string) {
  return api.post<Appointment>(`/appointments/${id}/check-in`);
}

export function cancelAppointment(id: string, reason?: string) {
  return api.post<Appointment>(`/appointments/${id}/cancel`, { reason });
}

export function rescheduleAppointment(id: string, scheduledStart: string, reason?: string) {
  return api.post<Appointment>(`/appointments/${id}/reschedule`, {
    scheduled_start: scheduledStart,
    reason,
  });
}
