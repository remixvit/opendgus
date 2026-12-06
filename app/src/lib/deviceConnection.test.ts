import { describe, expect, it } from "vitest";
import { deviceConnection, preferredPort } from "./deviceConnection";

describe("display connection preferences", () => {
  const ports = [{ port: "COM1" }, { port: "COM7" }];

  it("restores the selected port and baud across sessions without choosing the first port", () => {
    const stored: unknown = JSON.parse(JSON.stringify({ port: "COM7", baud: 57600 }));
    const saved = deviceConnection(stored);
    expect(saved).toEqual({ port: "COM7", baud: 57600 });
    expect(preferredPort(saved.port, ports)).toBe("COM7");
  });

  it("does not silently fall back to a different port when the saved device is unplugged", () => {
    expect(preferredPort("COM7", null)).toBe("");
    expect(preferredPort("COM7", ports.slice(0, 1))).toBe("");
    expect(preferredPort("COM7", ports)).toBe("COM7");
  });

  it("uses the regular defaults with missing or malformed preferences", () => {
    expect(preferredPort(deviceConnection(null).port, ports)).toBe("COM1");
    expect(deviceConnection({ port: 7, baud: -1 })).toEqual({ port: "", baud: undefined });
  });
});
