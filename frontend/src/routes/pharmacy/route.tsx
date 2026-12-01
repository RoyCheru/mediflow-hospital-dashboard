import { createFileRoute, Outlet } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { RoleGate } from "@/components/RoleGate";
import { roleNavigation } from "@/lib/navigation";
import { requireRole } from "@/lib/roleGuard";

/** PHM: the pharmacist's area. Admins use /admin/pharmacy (no dispensing). */
export const Route = createFileRoute("/pharmacy")({
  beforeLoad: requireRole(["PHARMACIST"]),
  component: PharmacyLayout,
});

function PharmacyLayout() {
  return (
    <RoleGate roles={["PHARMACIST"]}>
      <AppShell nav={roleNavigation.pharmacist}>
        <Outlet />
      </AppShell>
    </RoleGate>
  );
}
