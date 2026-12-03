import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ClipboardCheck, ClipboardList, FlaskConical, Settings } from "lucide-react";
import { PageHeader, Panel } from "@/components/kit";
import { useAuth } from "@/lib/auth";
import { canApproveCatalog, canViewLabSettings } from "@/lib/labAccess";
import { getLoincStatus, labKeys, listApprovals } from "@/lib/api/lab";

export const Route = createFileRoute("/lab/")({
  head: () => ({ meta: [{ title: "Laboratory — MediFlow" }] }),
  component: LabHome,
});

/** The worklist (phase 2), the catalog, approvals and settings. */
function LabHome() {
  const { user } = useAuth();
  const approvals = useQuery({ queryKey: labKeys.approvals, queryFn: listApprovals });
  const loinc = useQuery({ queryKey: labKeys.loincStatus, queryFn: getLoincStatus });
  const cards = [
    {
      to: "/lab/worklist" as const,
      icon: ClipboardList,
      title: "Worklist",
      text: "Incoming orders, sample collection and processing.",
      show: true,
    },
    {
      to: "/lab/catalog" as const,
      icon: FlaskConical,
      title: "Test catalog",
      text: "Tests, panels, parameters, reference ranges, rules and calculated fields.",
      show: true,
    },
    {
      to: "/lab/approvals" as const,
      icon: ClipboardCheck,
      title: `Approvals${approvals.data ? ` · ${approvals.data.items.length} waiting` : ""}`,
      text: "Drafts submitted for approval, with what changed.",
      show: true,
    },
    {
      to: "/lab/settings" as const,
      icon: Settings,
      title: "Lab settings",
      text: "Verification policy, INR calibrations and the LOINC table.",
      show: canViewLabSettings(user?.role),
    },
  ];
  return (
    <div>
      <PageHeader
        title="Laboratory"
        subtitle={
          canApproveCatalog(user?.role)
            ? "Manage and approve the test catalog."
            : "The test catalog is read-only for your role."
        }
      />
      <div className="grid gap-4 md:grid-cols-3">
        {cards
          .filter((card) => card.show)
          .map((card) => (
            <Link key={card.to} to={card.to} className="block">
              <Panel className="h-full transition-colors hover:bg-accent/40">
                <card.icon className="mb-2 h-6 w-6 text-primary" />
                <p className="font-semibold">{card.title}</p>
                <p className="mt-1 text-sm text-muted-foreground">{card.text}</p>
              </Panel>
            </Link>
          ))}
      </div>
      {loinc.data && !loinc.data.imported && (
        <p className="mt-6 text-sm text-muted-foreground">
          LOINC table not imported yet: catalog items show LOINC pending until it is imported and
          mapped (see Lab settings).
        </p>
      )}
    </div>
  );
}
