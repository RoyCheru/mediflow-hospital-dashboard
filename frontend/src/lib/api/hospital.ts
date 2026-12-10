import { api } from "@/lib/api/client";

export type HospitalProfile = {
  name: string;
  address: string;
  phone: string;
  email: string;
  logo_configured: boolean;
};

export const hospitalKeys = {
  profile: ["admin", "hospital-profile"] as const,
};

export function getHospitalProfile() {
  return api.get<HospitalProfile>("/admin/hospital-profile");
}

export function updateHospitalProfile(body: Partial<Omit<HospitalProfile, "logo_configured">>) {
  return api.patch<HospitalProfile>("/admin/hospital-profile", body);
}

export function uploadHospitalLogo(file: File) {
  const form = new FormData();
  form.append("file", file);
  return api.post<HospitalProfile>("/admin/hospital-profile/logo", form);
}
