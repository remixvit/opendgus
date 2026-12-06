# OpenDGUS Wi-Fi firmware runtime API

Generate with generate_esp_bridge_project(board="esp32s3_zero") (or esp32c3_super_mini).
In controller tools pass the same board and use wifi/src/controller.cpp. Read
wifi/src/vars.h for generated VP, page, and screensaver constants. Read
wifi/src/BridgeWifi.h and wifi/src/BridgePanel.h for full signatures.
Regenerate after HMI VP or page changes; controller.cpp survives regeneration.
Compile with compile_esp_bridge_project and build HMI separately with build.
No hardware writes from the built-in agent.

## Runtime ownership
The template owns setup, WiFiConnect, APPortal, NVS, UART1, DWIN upload and ESP OTA.
Use dwinUserSetup() and dwinUserLoop(HardwareSerial *display) only. If display
is null, skip all UART work; do not call begin on the supplied port or cache an
unconditional reference for background tasks. In the non-null branch create
one static DGUS panel(*display, false, 25); call panel.poll() often. Put
panel.onUpload(callback) and panel.screensaver(SCREENSAVER_PAGE,
SCREENSAVER_TIMEOUT_S, SCREENSAVER_WAKE_PAGE) in one-time UART setup. Make the
saver page touch-through-free (no controls except the clock display). Use
touch_upload where return-key widgets must report to the controller. Do not
modify DWIN system configuration or flash through the runtime API.

## Wi-Fi page
Call BridgeWifi::scan() on a Search button and display progress from scanState().
On done, count()/result(index, item) return a snapshot with SSID, signed RSSI,
and secured flag. Paginate e.g. 4 results/page with prev/next and one tap
per row; bind tap signals to slot indices, not cached SSID labels. Validate
against the current scan count before selecting, and retain the selected SSID
in ESP RAM, not the DWIN. For a hidden SSID allow manual name entry if desired.
Use status() for sta/ap, ssid, rssi, ip, gateway and apSsid, apIp, apChannel,
apClients. Use setAP(bool) from HMI, and refresh state afterwards rather than
assuming success. AP mode is separate from STA; online AP shows read-only
status and never accepts the authenticated flash protocol. With no saved
Wi-Fi, the initial captive portal is still available. join(ssid,password)
starts an asynchronous change; poll joinState() for actual result.
Failed changes never replace saved credentials; reconnect to the old station
when available. Do not attempt Wi-Fi changes from background callbacks.

## Status labels, keyboard and clocks
Use live_text with unicode text variables for SSIDs and dynamic labels and
BridgePanel::text(panel, VP_..., string, variableLengthWords) for output.
Use ascii_keypad on dedicated lower/upper/symbol pages bound to one uint16 VP;
all layouts report ASCII 32..126 plus KeyBackspace=8, KeyDone=13, KeyCancel=27,
KeyNextLayout=0x100. Handle layout cycling in the controller with setPage().
Store typed password bytes in a bounded buffer in ESP RAM; show only a mask
from the controller via a separate text VP, never the actual text on a VP,
in logs or in project files. Clear buffers on finish/cancel/leave. Call join
outside the DGUS callback (enqueue intent and handle later in loop). The full
printable ASCII password character set is available across the three layouts.
Use analog_clock for physical moving hands; it uses the DWIN RTC and generated
hand icons. On ESP configure SNTP/timezone once and convert to local time
without blocking; call BridgePanel::setClock(panel, localTm) at first valid
sync and periodically. For Krasnoyarsk, the POSIX TZ string is KRAT-7.
Do not manufacture a time while the clock is unsynchronized; show waiting
state until valid. OpenDGUS emulator renders the clock but does not run ESP C++.

## Pins and build
S3 Zero default RX=GPIO2 TX=GPIO1, C3 default RX=GPIO4 TX=GPIO5. Connect RX
to the display TX. Fresh boards use the project's UART baud and flash size.
Existing USB-provisioned UART attributes and pairing key are kept for OTA.
Use a CRC-off DGUS project, the Wi-Fi bridge does not support UART CRC.
Use the PlatformIO firmware.bin as the ESP OTA artifact. The DWIN UART
uploader excludes T5LCFG.CFG and the DWIN kernel; omit them for SD tests as well.


### Analog clock on a panel without an RTC

Use the `analog_clock` widget with `source: "controller"` and separate `uint16`
project variables in `hour_var`, `minute_var`, and `second_var` (skip the last
when `second_hand: false`). The widget rotates its icons using half-degree
angles, 0 at 12 o'clock and clockwise. In the controller call
`BridgePanel::setClockHands(panel, local, VP_CLOCK_HOUR, VP_CLOCK_MINUTE, VP_CLOCK_SECOND)`
with the real names from vars.h and a valid local time. For large digital
digits use a `live_text` variable updated from the same time. Never set the
panel RTC on this path. After SNTP succeeds, continue reading the ESP system
clock even if Wi-Fi is offline. The agent's `render_page(clock_time="10:08:30")`
can preview hand positions without writing to the project or hardware.
