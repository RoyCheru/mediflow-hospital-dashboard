import { api } from "@/lib/api/client";
import type {
  ListParams,
  Notification,
  NotificationChannelConfig,
  NotificationDelivery,
  NotificationRule,
  NotificationSettings,
  NotificationTemplate,
  Paginated,
} from "@/types/api";

export const notificationKeys = {
  mine: (params?: ListParams) => ["notifications", "mine", params] as const,
  unread: ["notifications", "unread"] as const,
  deliveries: (params?: ListParams) => ["admin", "notifications", "deliveries", params] as const,
  channels: ["admin", "notifications", "channels"] as const,
  rules: ["admin", "notifications", "rules"] as const,
  settings: ["admin", "notifications", "settings"] as const,
  templates: ["admin", "notifications", "templates"] as const,
};

export function listMyNotifications(params?: ListParams) {
  return api.get<Paginated<Notification>>("/notifications", params);
}

export function unreadNotificationCount() {
  return api.get<{ count: number }>("/notifications/unread-count");
}

export function markNotificationRead(id: string) {
  return api.post<Notification>(`/notifications/${id}/read`);
}

export function markAllNotificationsRead() {
  return api.post<{ updated: number }>("/notifications/read-all");
}

export function listDeliveries(params?: ListParams) {
  return api.get<Paginated<NotificationDelivery>>("/admin/notification-deliveries", params);
}

export function retryDelivery(id: string) {
  return api.post<NotificationDelivery>(`/admin/notification-deliveries/${id}/retry`);
}

export function listChannels() {
  return api.get<{ items: NotificationChannelConfig[] }>("/admin/notification-channels");
}

export function updateChannel(
  channel: string,
  body: {
    provider?: string;
    settings?: Record<string, unknown>;
    secrets?: Record<string, string>;
    enabled?: boolean;
    password?: string;
  },
) {
  return api.patch<NotificationChannelConfig>(`/admin/notification-channels/${channel}`, body);
}

export function testChannel(channel: string) {
  return api.post<{ ok: boolean; message: string }>(`/admin/notification-channels/${channel}/test`);
}

export function sendChannelTestMessage(channel: string, recipient: string) {
  return api.post<NotificationDelivery>(`/admin/notification-channels/${channel}/test-message`, {
    recipient,
  });
}

export function listRules() {
  return api.get<{ items: NotificationRule[] }>("/admin/notification-rules");
}

export function updateRule(eventType: string, body: Record<string, unknown>) {
  return api.patch<NotificationRule>(`/admin/notification-rules/${eventType}`, body);
}

export function getNotificationSettings() {
  return api.get<NotificationSettings>("/admin/notification-settings");
}

export function updateNotificationSettings(settings: Partial<NotificationSettings>) {
  return api.patch<NotificationSettings>("/admin/notification-settings", { settings });
}

export function listTemplates() {
  return api.get<{ items: NotificationTemplate[] }>("/admin/notification-templates");
}

export function updateTemplate(id: string, body: Record<string, unknown>) {
  return api.patch<NotificationTemplate>(`/admin/notification-templates/${id}`, body);
}
