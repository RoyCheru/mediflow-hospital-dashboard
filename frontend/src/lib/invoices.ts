/** List filter for "awaiting payment": invoices the server reports as payable (BIL-18). */
export const AWAITING_PAYMENT = "PAYABLE";

/** Short encounter reference (start of the visit or appointment id); the API search matches it. */
export function encounterRef(invoice: {
  visit_id: string | null;
  appointment_id: string | null;
}): string | null {
  const id = invoice.visit_id ?? invoice.appointment_id;
  return id ? id.slice(0, 8) : null;
}
