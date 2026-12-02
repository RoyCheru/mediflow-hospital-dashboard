import { createFileRoute } from "@tanstack/react-router";
import { NotificationsInbox } from "@/components/notifications/NotificationsInbox";

export const Route = createFileRoute("/lab/notifications")({
  head: () => ({ meta: [{ title: "Notifications — MediFlow" }] }),
  component: NotificationsInbox,
});
