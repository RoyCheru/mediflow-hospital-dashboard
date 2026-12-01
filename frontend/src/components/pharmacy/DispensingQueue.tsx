import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pill } from "lucide-react";
import { toast } from "sonner";
import { Badge, Field, Modal, Panel, inputCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { ApiError, errorMessage } from "@/lib/api/client";
import { dispense, getDispensingQueue, pharmacyKeys } from "@/lib/api/pharmacy";
import { formatDate, formatDateTime } from "@/lib/format";
import { newIdempotencyKey } from "@/lib/pharmacy";
import type { QueueItem, QueuePrescription } from "@/types/api";

/** PHM-3: prescriptions awaiting dispensing (pharmacist only). */
export function DispensingQueue() {
  const queue = useQuery({
    queryKey: pharmacyKeys.queue,
    queryFn: getDispensingQueue,
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });
  const [target, setTarget] = useState<{ prescription: QueuePrescription; item: QueueItem } | null>(
    null,
  );
  const items = queue.data?.items ?? [];

  return (
    <Panel title={`Awaiting dispensing · ${items.length}`}>
      {queue.isLoading ? (
        <LoadingRows rows={3} />
      ) : queue.error ? (
        <ErrorBlock error={queue.error} onRetry={() => void queue.refetch()} />
      ) : items.length === 0 ? (
        <EmptyBlock
          title="Nothing to dispense"
          message="Prescriptions appear here when a doctor prescribes from the catalog."
          icon={<Pill className="h-5 w-5" />}
        />
      ) : (
        <ol className="space-y-3" aria-label="Dispensing queue">
          {items.map((prescription) => (
            <li
              key={prescription.prescription_id}
              aria-label={prescription.patient_name ?? "Patient"}
              className="rounded-xl border border-border bg-secondary/40 p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-semibold">{prescription.patient_name ?? "Patient"}</p>
                <span className="text-xs text-muted-foreground">
                  {prescription.patient_number} · {formatDateTime(prescription.issued_at)}
                </span>
                {prescription.allergies && prescription.allergies.toLowerCase() !== "none" && (
                  <Badge tone="danger">{`Allergy: ${prescription.allergies}`}</Badge>
                )}
              </div>
              <ul className="mt-2 space-y-2">
                {prescription.items.map((item) => (
                  <li
                    key={item.id}
                    aria-label={item.drug_name}
                    className="flex flex-wrap items-center gap-3 rounded-lg bg-card p-2.5"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{item.drug_name}</p>
                      <p className="text-xs text-muted-foreground">
                        {[item.dose, item.frequency, item.duration].join(" · ")}
                      </p>
                      <p className="text-xs">
                        {`Prescribed ${item.prescribed ?? "—"} · dispensed ${item.dispensed} · remaining ${item.remaining}`}
                        {item.available !== null && ` · in stock ${item.available}`}
                      </p>
                    </div>
                    {!item.in_catalog ? (
                      <Badge tone="warning">Not in catalog: cannot dispense</Badge>
                    ) : item.remaining === 0 ? (
                      <Badge tone="success">Dispensed</Badge>
                    ) : (
                      <Button size="sm" onClick={() => setTarget({ prescription, item })}>
                        Dispense
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
      )}
      {target && (
        <DispenseDialog
          prescription={target.prescription}
          item={target.item}
          onClose={() => setTarget(null)}
        />
      )}
    </Panel>
  );
}

function DispenseDialog({
  prescription,
  item,
  onClose,
}: {
  prescription: QueuePrescription;
  item: QueueItem;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [quantity, setQuantity] = useState(String(item.remaining));
  const [error, setError] = useState<string | null>(null);
  // One key per intended dispense: a retried click replays instead of dispensing twice.
  const key = useRef(newIdempotencyKey());
  const run = useMutation({
    mutationFn: () =>
      dispense({ prescription_item_id: item.id, quantity: Number(quantity) }, key.current),
    onSuccess: (result) => {
      const batches = result.allocations
        .map((allocation) => `${allocation.quantity} from ${allocation.batch_number}`)
        .join(", ");
      toast.success(`Dispensed ${result.quantity} (${batches})`);
      void queryClient.invalidateQueries({ queryKey: pharmacyKeys.all });
      onClose();
    },
    onError: (failure: unknown) => {
      // A refused dispense changed nothing; the next attempt is a new request.
      key.current = newIdempotencyKey();
      if (failure instanceof ApiError && failure.code === "INSUFFICIENT_STOCK") {
        const details = failure.details as { available?: number } | null;
        setError(
          `Not enough stock: only ${details?.available ?? 0} available. Dispense a smaller quantity or receive stock first.`,
        );
      } else if (failure instanceof ApiError && failure.code === "EXCEEDS_PRESCRIBED") {
        const details = failure.details as { remaining?: number } | null;
        setError(`Only ${details?.remaining ?? 0} remain on this prescription.`);
      } else {
        setError(errorMessage(failure));
      }
    },
  });
  const submit = () => {
    const value = Number(quantity);
    if (!Number.isInteger(value) || value <= 0) return setError("Enter a whole number above zero.");
    if (value > item.remaining)
      return setError(`Only ${item.remaining} remain on this prescription.`);
    setError(null);
    run.mutate();
  };

  return (
    <Modal
      open
      onClose={onClose}
      title="Dispense"
      subtitle={`${item.drug_name} · ${prescription.patient_name ?? "Patient"}`}
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={run.isPending}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={run.isPending}>
            {run.isPending ? "Dispensing…" : "Confirm dispense"}
          </Button>
        </>
      }
    >
      <form
        aria-label="Dispense"
        className="space-y-3"
        onSubmit={(event) => event.preventDefault()}
      >
        <Field label="Quantity">
          <input
            type="number"
            min={1}
            max={item.remaining}
            className={inputCls}
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
          />
        </Field>
        <section aria-label="Batches to use">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            Batches to use (first expiry, first out)
          </p>
          {item.plan.length === 0 ? (
            <p className="mt-1 text-sm text-muted-foreground">No dispensable stock.</p>
          ) : (
            <ul className="mt-1 space-y-1 text-sm">
              {item.plan.map((row) => (
                <li key={row.batch_id} className="flex gap-2">
                  <span className="font-semibold">{row.batch_number}</span>
                  <span className="text-muted-foreground">
                    expires {formatDate(row.expiry_date)}
                  </span>
                  <span className="ml-auto">{row.quantity}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-1 text-xs text-muted-foreground">
            The server re-checks and locks the batches when you confirm.
          </p>
        </section>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-sm font-medium text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}
