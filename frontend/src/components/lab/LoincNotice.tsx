/** Required LOINC copyright notice (shown in the lab area footer). */
export const LOINC_NOTICE =
  "This material contains content from LOINC® (http://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license at http://loinc.org/license. LOINC® is a registered United States trademark of Regenstrief Institute, Inc.";

export function LoincNotice() {
  return (
    <footer
      aria-label="LOINC notice"
      className="mt-10 border-t border-border pt-4 text-[11px] text-muted-foreground"
    >
      {LOINC_NOTICE}
    </footer>
  );
}
