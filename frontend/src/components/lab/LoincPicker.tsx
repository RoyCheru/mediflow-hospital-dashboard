import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Modal, inputCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { getLoincStatus, labKeys, searchLoinc, setLoinc } from "@/lib/api/lab";

/** Search the imported LOINC table and set a code (status "manual"). */
export function LoincPicker({
  kind,
  id,
  testId,
  onClose,
}: {
  kind: "test" | "panel" | "parameter";
  id: string;
  testId: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [q, setQ] = useState("");
  const [error, setError] = useState<string | null>(null);
  const status = useQuery({ queryKey: labKeys.loincStatus, queryFn: getLoincStatus });
  const results = useQuery({
    queryKey: labKeys.loincSearch(q),
    queryFn: () => searchLoinc(q),
    enabled: q.trim().length >= 2 && Boolean(status.data?.imported),
  });
  const pick = useMutation({
    mutationFn: (loinc: string | null) => setLoinc(kind, id, loinc),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: kind === "panel" ? labKeys.panel(id) : labKeys.test(testId),
      });
      void queryClient.invalidateQueries({ queryKey: ["lab", "catalog"] });
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  return (
    <Modal open onClose={onClose} wide title="Choose a LOINC code">
      {status.data && !status.data.imported ? (
        <p className="text-sm text-muted-foreground">
          The LOINC table is not imported yet. Download it from loinc.org (free account) and run
          <code className="mx-1">flask lab-import-loinc /path/to/Loinc.csv</code>.
        </p>
      ) : (
        <>
          <input
            className={inputCls}
            autoFocus
            placeholder="Search LOINC number, name or component"
            aria-label="Search LOINC"
            value={q}
            onChange={(event) => setQ(event.target.value)}
          />
          <ul className="mt-3 max-h-80 space-y-1 overflow-y-auto" aria-label="LOINC results">
            {results.data?.items.map((term) => (
              <li key={term.loinc_num}>
                <button
                  type="button"
                  className="w-full rounded-lg bg-secondary/50 px-3 py-2 text-left text-sm hover:bg-accent"
                  onClick={() => pick.mutate(term.loinc_num)}
                >
                  <span className="font-mono">{term.loinc_num}</span> {term.long_common_name}
                  <span className="block text-[11px] text-muted-foreground">
                    {[term.component, term.property, term.system, term.scale, term.method]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <Button className="mt-3" variant="ghost" onClick={() => pick.mutate(null)}>
            Clear code (back to pending)
          </Button>
        </>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}
