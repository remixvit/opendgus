export const DEVICE_CONNECTION_KEY = "device.connection";
export const DEVICE_BAUD_RATES: readonly number[] = [9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600];

export function deviceConnection(value: unknown): { port: string; baud?: number } {
  if (!value || typeof value !== "object") return { port: "" };
  const saved = value as { port?: unknown; baud?: unknown };
  const port = typeof saved.port === "string" ? saved.port.trim() : "";
  const baud = typeof saved.baud === "number" && Number.isInteger(saved.baud) && saved.baud > 0
    ? saved.baud : undefined;
  return { port, baud };
}

export function preferredPort(preferred: string, ports: readonly { port: string }[] | null): string {
  if (!ports?.length) return "";
  if (!preferred) return ports[0].port;
  // Do not silently target a different adapter for an upload.
  return ports.some((item) => item.port === preferred) ? preferred : "";
}
