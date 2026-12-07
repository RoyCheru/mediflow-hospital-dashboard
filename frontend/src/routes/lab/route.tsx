import { createFileRoute, Outlet } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { RoleGate } from "@/components/RoleGate";
import { LoincNotice } from "@/components/lab/LoincNotice";
import { useAuth } from "@/lib/auth";
import { LAB_AREA_ROLES, canViewLabSettings } from "@/lib/labAccess";
import { roleNavigation } from "@/lib/navigation";
import { requireRole } from "@/lib/roleGuard";

/** LAB-1: the lab area. Lab roles land here; admins open it read-only. */
export const Route = createFileRoute("/lab")({
  beforeLoad: requireRole(LAB_AREA_ROLES),
  component: LabLayout,
});

function LabLayout() {
  const { user } = useAuth();
  const labNav = {
    ...roleNavigation.lab,
    // Technicians do not see the settings link (the server refuses them anyway).
    groups: roleNavigation.lab.groups.map((group) => ({
      ...group,
      items: group.items.filter(
        (item) => item.to !== "/lab/settings" || canViewLabSettings(user?.role),
      ),
    })),
  };
  return (
    <RoleGate roles={LAB_AREA_ROLES}>
      <AppShell nav={user?.role === "ADMIN" ? roleNavigation.admin : labNav}>
        <Outlet />
        <LoincNotice />
      </AppShell>
    </RoleGate>
  );
}
