/** "12 min", "3 h 5 min", "2 d 4 h" since a timestamp (turnaround display). */
export function elapsedSince(value: string | null | undefined, now: number = Date.now()) {
  if (!value) return "—";
  const minutes = Math.max(0, Math.floor((now - new Date(value).getTime()) / 60000));
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ${minutes % 60} min`;
  return `${Math.floor(hours / 24)} d ${hours % 24} h`;
}
