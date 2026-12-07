import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Field, Panel, inputCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { labKeys, linkBilling } from "@/lib/api/lab";
import { listServices } from "@/lib/api/management";
import { formatKshMinor } from "@/lib/format";
import type { Service } from "@/types/api";

/**
 * LAB-6: which priced service bills this test or panel (a panel is billed as
 * one line at its own price). Prices are effective-dated in Services and
 * prices; the price in force at signing is frozen on the order's invoice.
 * Admin only; not part of the versioned catalog snapshot. Without a price the
 * item is not orderable (UAT POT-1).
 */
export function BillingLinkCard({
  kind,
  id,
  current,
  canEdit,
}: {
  kind: "test" | "panel";
  id: string;
  current: Service | null | undefined;
  canEdit: boolean;
}) {
  const queryClient = useQueryClient();
  const services = useQuery({
    queryKey: ["services", "all"],
    queryFn: () => listServices({ page_size: 200 }),
    enabled: canEdit,
  });
  const [choice, setChoice] = useState(current?.id ?? "");
  const save = useMutation({
    mutationFn: () => linkBilling(kind, id, choice || null),
    onSuccess: () => {
      toast.success("Billing service saved");
      void queryClient.invalidateQueries({ queryKey: labKeys.all });
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  return (
    <Panel title="Billing">
      <p className="text-sm" aria-label="Billing service">
        {current
          ? `${current.name} (${current.code}) · ${
              current.current_price_minor === null
                ? "no current price"
                : formatKshMinor(current.current_price_minor)
            }`
          : `No priced service linked: doctors cannot order this ${kind}. An administrator must link this ${kind} to a priced service.`}
      </p>
      {canEdit && (
        <form
          className="mt-3 flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Service">
            <select
              className={inputCls}
              value={choice}
              onChange={(event) => setChoice(event.target.value)}
            >
              <option value="">None</option>
              {services.data?.items
                .filter((item) => item.is_active)
                .map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} ({item.code})
                    {item.current_price_minor === null
                      ? " · no price"
                      : ` · ${formatKshMinor(item.current_price_minor)}`}
                  </option>
                ))}
            </select>
          </Field>
          <Button type="submit" disabled={save.isPending}>
            Save
          </Button>
        </form>
      )}
    </Panel>
  );
}
