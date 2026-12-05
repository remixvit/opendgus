# OpenDGUS_Ru ESP32 network controller

- `pio run` builds the LAN bridge for C3 Super Mini and Waveshare S3 Zero.
  This uses the same canonical firmware source that the editor exports.
- First install the firmware over USB. For a new board, join the temporary
  OpenDGUS-Setup-XXXX network from a phone, then open http://192.168.4.1.
  The page uses WiFiConnect and APPortal from mpcb-iot-core. Choose the
  local Wi-Fi, then close the setup access point (it also closes by itself).
  This access point is open; use it only in a trusted place, or provision over
  USB instead if you don't want to enter Wi-Fi credentials on the setup page.
- In Upload > Wi-Fi ESP32 > Set up or pair ESP32, select the COM port and
  click Pair over USB once. The key stays local, outside the project, and
  the USB cable is no longer needed afterwards. The LAN web page at the
  board's IP shows status only; uploads and OTA still use OpenDGUS_Ru.
- Web setup on a new board defaults to DWIN 8 MiB at 115200 baud. To change
  these UART parameters, use the USB setup option with the correct project
  open. It does not change the DWIN's own configuration.
- C3 default ESP RX/TX pins are GPIO4/5; S3 defaults are GPIO2/1.
  Connect RX to the other device's TX, and join grounds. The S3 mapping was verified
  against a real DWIN by reading its version and page at 115200 without flash writes.
  Check TTL/RS-232 compatibility and the real flash size before enabling updates.
- **Build & upload** streams project blocks (32 KiB) from the editor to DWIN over
  the paired ESP on the local network. It does not update `T5LCFG.CFG`, load controller
  firmware, or read back assets. With a broken connection or power loss the DWIN
  project can be incomplete. Do not use trial firmware on a production display;
  have the known-good DWIN_SET and the normal SD recovery route ready.
- **Update ESP32** uses a project-relative application .bin, checks chip and size,
  and updates the inactive partition. Use bridge-compatible firmware to retain
  network updates. Acknowledgement means reboot requested, not a verified reboot.
- In **Controller**, choose C3 or S3 and **Wi-Fi firmware**. Edit
  `wifi/src/controller.cpp` (user hooks); regeneration keeps it and refreshes the VP
  header. **Compile** produces a project-relative .bin, without writing hardware.
- MCP exposes `esp_network_info`, `esp_upload_display`, `esp_ota_update`,
  `generate_esp_bridge_project`, `compile_esp_bridge_project` and existing controller
  file tools. The two hardware writes require explicit user permission. The
  built-in AI designer can prepare/compile but cannot issue hardware writes.

## Original dry-run bench

`pio run -e c3_bench` or `pio run -e s3_bench` builds the earlier isolated
OpenDGUS-Bench access point. It does not access DWIN. For synthetic data, use
`python send_stage.py package.zip` (max 1 MiB) with the temporary bench key
shown over USB. Never route the open bench network to the LAN or Internet.
