import type { QueryClient } from "@tanstack/react-query";

/**
 * After any mutation that can change a visit's billing state (payment, void or
 * refund decision, reissue, visit completion, force-complete), refresh every
 * screen that shows it: reception and cashier billing, admin billing and
 * dashboard counts, admin visits, the doctor's bill and the patient's invoices.
 * All billing and admin lists live under the "admin" key root.
 */
export function invalidateBillingViews(queryClient: QueryClient) {
  for (const root of ["admin", "clinical", "doctor", "patient"]) {
    void queryClient.invalidateQueries({ queryKey: [root] });
  }
}
