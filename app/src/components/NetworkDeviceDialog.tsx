import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { bridge, type UploadProgress } from "../lib/api";
import { useStore } from "../store";
import { Modal } from "./Modal";

const HOST_SETTING = "device.espHost";
type EspInfo = { chip?: string; dwin_configured?: boolean; dwin_version?: number; dwin_page?: number; dwin_control?: boolean; ota_max_bytes?: number };
type Result = { uploaded?: string[]; skipped?: string[]; fonts_current?: boolean; note?: string };

export function NetworkDeviceDialog({ onClose, onSerial }: { onClose: () => void; onSerial: () => void }) {
  const { t } = useTranslation();
  const api = useStore(s => s.api)!;
  const folder = useStore(s => s.folder);
  const editorPage = useStore(s => s.pageId);
  const [host, setHost] = useState("");
  const [hosts, setHosts] = useState<string[]>([]);
  const [key, setKey] = useState("");
  const [pairing, setPairing] = useState(false);
  const [info, setInfo] = useState<EspInfo | null>(null);
  const [image, setImage] = useState("");
  const [busy, setBusy] = useState<"connect" | "setup" | "display" | "ota" | "page" | null>(null);
  const [setup, setSetup] = useState(false);
  const [ports, setPorts] = useState<{ port: string; description: string }[]>([]);
  const [setupPort, setSetupPort] = useState("");
  const [ssid, setSsid] = useState("");
  const [usbFallback, setUsbFallback] = useState(false);
  const [password, setPassword] = useState("");
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [overwrite, setOverwrite] = useState(false);
  const [fontOverride, setFontOverride] = useState<boolean | null>(null);
  const [fontsCurrent, setFontsCurrent] = useState(false);
  const includeFonts = fontOverride ?? !fontsCurrent;
  const checkFonts = async (host: string) => {
    try {
      const state = await api.tool<{ fonts_current: boolean }>("esp_display_font_status", { host });
      setFontsCurrent(state.fonts_current);
    } catch { setFontsCurrent(false); }
  };
  const ip = host.trim();
  const paired = hosts.includes(ip);
  const chip = info?.chip === "esp32c3" || info?.chip === "esp32s3" ? info.chip : null;

  useEffect(() => {
    let active = true;
    void Promise.all([api.pairedEspAddresses(), bridge.settingsGet(HOST_SETTING).catch(() => null)])
      .then(([p, remembered]) => {
        if (!active) return;
        setHosts(p.hosts);
        setHost(typeof remembered === "string" ? remembered : p.hosts[0] ?? "");
      })
      .catch(e => { if (active) setError(String(e.message ?? e)); });
    return () => { active = false; };
  }, [api]);

  const connect = async () => {
    setBusy("connect"); setError(""); setInfo(null); setStatus("");
    try {
      if (key.trim()) {
        await api.pairEsp(ip, key);
        setHosts(old => Array.from(new Set([...old, ip])));
        setKey(""); setPairing(false);
      }
      setInfo(await api.tool<EspInfo>("esp_network_info", { host: ip }));
      await checkFonts(ip);
      await bridge.settingsSet(HOST_SETTING, ip).catch(() => false);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(null); }
  };

  const openSetup = async () => {
    setSetup(!setup);
    if (setup) return;
    try { setPorts(await api.tool<{ port: string; description: string }[]>("list_serial_ports")); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };

  const configureUsb = async (fallback = false) => {
    setBusy("setup"); setError(""); setInfo(null); setStatus("");
    try {
      await useStore.getState().flushSave();
      const result = fallback ? await api.setupEsp<EspInfo>(setupPort, ssid, password)
        : await api.pairEspUsb<EspInfo>(setupPort);
      setHost(result.host); setInfo(result.info); setFontOverride(null);
      await checkFonts(result.host);
      setHosts(old => Array.from(new Set([...old, result.host])));
      setSetup(false);
      await bridge.settingsSet(HOST_SETTING, result.host).catch(() => false);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setPassword(""); setBusy(null); }
  };

  const runUpload = async (kind: "display" | "ota") => {
    if (!paired || (kind === "ota" && (!chip || !image))) return;
    setBusy(kind); setProgress(null); setError(""); setStatus("");
    const timer = setInterval(() => void api.uploadProgress().then(p => {
      if (!["done", "idle", "error"].includes(p.phase)) setProgress(p);
    }).catch(() => undefined), 350);
    try {
      await useStore.getState().flushSave();
      const result = await api.tool<Result>(
        kind === "display" ? "esp_upload_display" : "esp_ota_update",
        kind === "display" ? { host: ip, confirm: true, ...(fontOverride === null ? {} : { include_fonts: fontOverride }) } : { host: ip, board: chip, image: image.trim(), confirm: true });
      setStatus([t(kind === "display" ? "device.uploaded" : "device.espOtaSent"), result.note,
        result.skipped?.length ? t("device.skipped", { files: result.skipped.join(", ") }) : ""].filter(Boolean).join(" "));
      if (kind === "display") { setFontsCurrent(result.fonts_current === true); setFontOverride(null); }
      if (kind === "ota") setInfo(null);
    } catch (e) { if (kind === "display") { setFontsCurrent(false); setFontOverride(null); } setError(e instanceof Error ? e.message : String(e)); }
    finally { clearInterval(timer); setBusy(null); setOverwrite(false); }
  };

  const showPage = async () => {
    setBusy("page"); setError(""); setStatus("");
    try {
      await useStore.getState().flushSave();
      const { dwin_page } = await api.tool<{ dwin_page: number }>("esp_set_display_page",
        { host: ip, page: editorPage });
      setInfo(old => old ? { ...old, dwin_page } : old);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(null); }
  };

  const chooseImage = async () => {
    if (!folder || !bridge.openFirmware) return;
    const file = await bridge.openFirmware(folder);
    if (file === "") setError(t("device.espImageOutside"));
    else if (file) { setImage(file); setError(""); }
  };
  const phase = progress?.phase ?? "build";
  const version = typeof info?.dwin_version === "number" ? "0x" + info.dwin_version.toString(16).toUpperCase() : null;

  return (
    <Modal title={t("device.title")} onClose={() => !busy && onClose()} width={600}
      footer={<button className="btn" disabled={!!busy} onClick={onClose}>{t("common.close")}</button>}>
      <div className="form-col">
        <div className="seg">
          <button disabled={!!busy} onClick={onSerial}>USB / UART</button>
          <button className="on">Wi-Fi ESP32</button>
        </div>
        <button className="btn sm ghost" disabled={!!busy} onClick={() => void openSetup()}>{t("device.espUsbSetup")}</button>
        {setup && <div className="form-col">
          <select aria-label={t("device.port")} value={setupPort} disabled={!!busy} onChange={e => setSetupPort(e.target.value)}>
            <option value="">{t("device.selectPort")}</option>
            {ports.map(p => <option key={p.port} value={p.port}>{p.port} - {p.description}</option>)}
          </select>
          <p className="muted small">{t("device.espPortalHint")}</p>
          <button className="btn primary" disabled={!setupPort || !!busy} onClick={() => void configureUsb()}>
            {t(busy === "setup" ? "device.testing" : "device.espPairUsb")}</button>
          <button className="btn sm ghost" disabled={!!busy} onClick={() => setUsbFallback(!usbFallback)}>
            {t("device.espUsbFallback")}</button>
          {usbFallback && <>
          <label className="field"><span>{t("device.espWifiName")}</span>
            <input value={ssid} disabled={!!busy} onChange={e => setSsid(e.target.value)} />
          </label>
          <label className="field"><span>{t("device.espWifiPassword")}</span>
            <input type="password" autoComplete="off" value={password} disabled={!!busy}
              onChange={e => setPassword(e.target.value)} />
          </label>
          <button className="btn primary" disabled={!setupPort || !ssid || !!busy} onClick={() => void configureUsb(true)}>
            {t(busy === "setup" ? "device.testing" : "device.espJoinWifi")}</button>
          </>}
        </div>}
        <label className="field"><span>{t("device.espAddress")}</span>
          <input value={host} list="opendgus-esp-addresses" placeholder="192.168.1.50" disabled={!!busy}
            onChange={e => { setHost(e.target.value); setKey(""); setInfo(null); setStatus(""); setOverwrite(false); setFontsCurrent(false); setFontOverride(null); }} />
          <datalist id="opendgus-esp-addresses">{hosts.map(item => <option key={item} value={item} />)}</datalist>
        </label>
        {(!paired || pairing) ? (
          <label className="field"><span>{t("device.espPairingKey")}</span>
            <input type="password" value={key} disabled={!!busy} maxLength={64} autoComplete="off" onChange={e => setKey(e.target.value)} />
          </label>
        ) : (
          <button className="btn sm ghost" disabled={!!busy} onClick={() => setPairing(true)}>{t("device.espReplaceKey")}</button>
        )}
        <button className="btn" disabled={!ip || !!busy || ((!paired || pairing) && key.trim().length !== 64)}
          onClick={() => void connect()}>{t(busy === "connect" ? "device.testing" : "device.test")}</button>
        {info && <div className="alert ok">{info.chip}
          {version ? ` · DWIN ${version} · ${t("device.espPage", { page: info.dwin_page })}`
            : info.dwin_configured ? "" : ` · ${t("device.espDwinNotConfigured")}`}</div>}
        {!!info?.dwin_control && !!version && !!folder && <button className="btn" disabled={!!busy}
          onClick={() => void showPage()}>{t("device.espShowPage", { page: editorPage })}</button>}
        <div className="danger-zone">
          <h4>{t("device.uploadTitle")}</h4>
          <label className="check" title={t("device.includeFontsHint")}>
            <input type="checkbox" checked={includeFonts} disabled={!!busy || !version}
              onChange={e => setFontOverride(e.target.checked)} /> {t("device.includeFonts")}
          </label>
          {fontOverride === null && fontsCurrent && <p className="muted small">{t("device.fontsAuto")}</p>}
          <label className="check">
            <input type="checkbox" checked={overwrite} disabled={!!busy || !version}
              onChange={e => setOverwrite(e.target.checked)} /> {t("device.confirm")}
          </label>
          <button className="btn danger" disabled={!!busy || !overwrite || !version}
            onClick={() => void runUpload("display")}>{t("device.upload")}</button>
        </div>
        <div className="field">
          <span>{t("device.espOta")}</span>
          <span className="muted small">{t("device.espOtaHint")}</span>
          <div className="row gap">
            <input className="grow" value={image} disabled={!!busy} placeholder="controller/firmware.bin"
              onChange={e => setImage(e.target.value)} />
            {!!bridge.openFirmware && <button className="btn" disabled={!!busy || !folder} onClick={() => void chooseImage()}>
              {t("device.espChooseBin")}</button>}
            <button className="btn primary" disabled={!!busy || !chip || !image.trim()} onClick={() => void runUpload("ota")}>
              {t("device.espOta")}</button>
          </div>
        </div>
        {(busy === "display" || busy === "ota") && <div className="upload-progress">
          <progress aria-label={t(`device.phase.${phase}`, { file: progress?.file ?? "" })}
            value={progress?.total ? progress.done ?? 0 : undefined} max={progress?.total || undefined} />
          <p className="muted small">{t(`device.phase.${phase}`, { file: progress?.file ?? "" })}</p>
        </div>}
        {error && <div className="alert error">{error}</div>}
        {status && <div className="alert ok">{status}</div>}
      </div>
    </Modal>
  );
}
