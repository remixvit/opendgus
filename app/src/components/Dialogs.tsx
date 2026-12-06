import { Fragment, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { bridge, type UploadProgress } from "../lib/api";
import { DEVICE_BAUD_RATES, deviceConnection, preferredPort, DEVICE_CONNECTION_KEY } from "../lib/deviceConnection";
import { findItem } from "../lib/project";
import { useStore } from "../store";
import { Icon } from "./Icons";
import { Modal } from "./Modal";
import { NetworkDeviceDialog } from "./NetworkDeviceDialog";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** "error: c3: outside the screen" -> {level, where, message} */
export function parseIssue(s: string) {
  const m = /^(error|warning):\s*([^:]*):\s*(.*)$/s.exec(s);
  return m ? { level: m[1], where: m[2].trim(), message: m[3] } : { level: "warning", where: "", message: s };
}

function IssueList({ issues, onPick }: { issues: string[]; onPick: (id: string) => void }) {
  const { t } = useTranslation();
  if (!issues.length) return <div className="alert ok"><Icon name="check" /> {t("validate.noIssues")}</div>;
  return (
    <ul className="issue-list">
      {issues.map((s, i) => {
        const is = parseIssue(s);
        return (
          <li key={i} className={`issue ${is.level}`}>
            <Icon name={is.level === "error" ? "error" : "warning"} />
            <div className="grow">
              {is.where && <button className="link mono" onClick={() => onPick(is.where)}>{is.where}</button>} {is.message}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function usePick(onClose: () => void) {
  return (id: string) => {
    const s = useStore.getState();
    const f = s.project && findItem(s.project, id);
    if (!f) return;
    s.setPage(f.page.id);
    s.select([id]);
    s.setRightTab("props");
    onClose();
  };
}

export function ValidateDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [res, setRes] = useState<{ ok: boolean; issues: string[]; pages: number[]; icons: number; flash_used_bytes: number; flash_capacity_bytes: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const pick = usePick(onClose);
  useEffect(() => {
    const s = useStore.getState();
    void s.flushSave().then(() => s.api!.tool("validate")).then(setRes).catch((e) => setErr(errText(e)));
  }, []);
  return (
    <Modal title={t("validate.title")} onClose={onClose} width={620}
      footer={<button className="btn" onClick={onClose}>{t("common.close")}</button>}>
      {!res && !err && <div className="center"><div className="spinner" /></div>}
      {err && <div className="alert error">{err}</div>}
      {res && (
        <>
          <div className="summary">
            <span className={`chip ${res.ok ? "ok" : "bad"}`}>{res.ok ? t("validate.ok") : t("validate.failed")}</span>
            <span className="chip">{t("validate.pages", { count: res.pages.length })}</span>
            <span className="chip">{t("validate.icons", { count: res.icons })}</span>
            {res.flash_used_bytes > 0 && <span className="chip">{t("validate.flash", {
              used: (res.flash_used_bytes / 1048576).toFixed(2), total: (res.flash_capacity_bytes / 1048576).toFixed(0),
            })}</span>}
          </div>
          <IssueList issues={res.issues} onPick={pick} />
        </>
      )}
    </Modal>
  );
}

interface BuildResult {
  ok: boolean;
  out: string;
  files: Record<string, { slot: number | null; size: number; sha256?: string }>;
  issues: string[];
  variables: Record<string, string>;
}

export function BuildDialog({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const [res, setRes] = useState<BuildResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const pick = usePick(onClose);
  useEffect(() => {
    const s = useStore.getState();
    void s.flushSave()
      .then(() => s.api!.tool<BuildResult>("build"))
      .then((r) => { setRes(r); s.setVpMap(r.variables); })
      .catch((e) => setErr(errText(e)));
  }, []);
  const total = res ? Object.values(res.files).reduce((a, f) => a + (f.size || 0), 0) : 0;
  return (
    <Modal title={t("build.title")} onClose={onClose} width={720}
      footer={
        <>
          {res && <button className="btn" onClick={() => void bridge.openPath(res.out)}><Icon name="folder" /> {t("build.openFolder")}</button>}
          <div className="spacer" />
          <button className="btn primary" onClick={onClose}>{t("common.close")}</button>
        </>
      }>
      {!res && !err && <div className="center"><div className="spinner" /><p className="muted">{t("build.building")}</p></div>}
      {err && <div className="alert error">{err}</div>}
      {res && (
        <>
          <div className="summary">
            <span className={`chip ${res.ok ? "ok" : "bad"}`}>{res.ok ? t("build.ok") : t("build.failed")}</span>
            <span className="chip mono" title={res.out}>{res.out}</span>
          </div>
          <div className="two-col">
            <div>
              <h4 className="group-title">{t("build.files")}</h4>
              <table className="table">
                <thead><tr><th>{t("build.file")}</th><th>{t("build.slot")}</th><th className="num">{t("build.size")}</th></tr></thead>
                <tbody>
                  {Object.entries(res.files).map(([n, f]) => (
                    <tr key={n}><td className="mono">{n}</td><td>{f.slot ?? "—"}</td><td className="num">{(f.size / 1024).toFixed(1)} KB</td></tr>
                  ))}
                  <tr className="total"><td>{t("build.total")}</td><td /><td className="num">{(total / 1024).toFixed(1)} KB</td></tr>
                </tbody>
              </table>
            </div>
            <div>
              <h4 className="group-title">{t("build.variables")}</h4>
              <table className="table">
                <thead><tr><th>{t("vars.name")}</th><th>VP</th></tr></thead>
                <tbody>
                  {Object.entries(res.variables).map(([n, vp]) => <tr key={n}><td className="mono">{n}</td><td className="mono">{vp}</td></tr>)}
                </tbody>
              </table>
              <p className="muted small">{t("build.varsHint")}</p>
            </div>
          </div>
          {res.issues.length > 0 && (
            <>
              <h4 className="group-title">{t("validate.issues")}</h4>
              <IssueList issues={res.issues} onPick={pick} />
            </>
          )}
        </>
      )}
    </Modal>
  );
}

function UploadBar({ p }: { p: UploadProgress | null }) {
  const { t } = useTranslation();
  const phase = p?.phase ?? "build";
  const total = p?.total ?? 0;
  const done = p?.done ?? 0;
  const frac = total ? Math.min(1, done / total) : 0;
  // ETA from the write rate so far (the 2 s pause before writing is excluded by measuring from the first byte)
  const [start, setStart] = useState<{ t: number; done: number } | null>(null);
  useEffect(() => { if (phase === "write" && !start && p?.elapsed != null) setStart({ t: p.elapsed, done }); }, [phase, p?.elapsed]);
  let eta: number | null = null;
  if (phase === "write" && start && p?.elapsed != null && done > start.done) {
    eta = ((total - done) * (p.elapsed - start.t)) / (done - start.done);
  }
  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
  return (
    <div className="upload-progress">
      <div className="upload-bar"><div style={{ width: `${(phase === "reset" || phase === "done" ? 1 : frac) * 100}%` }} /></div>
      <div className="row gap small muted">
        <span className="grow">
          {t(`device.phase.${phase}`, { file: p?.file ?? "" })}
          {phase === "write" && total > 0 && ` · ${Math.round(done / 1024)} / ${Math.round(total / 1024)} KB`}
        </span>
        <span>{Math.round(frac * 100)}%{eta != null && ` · ${t("device.remaining", { time: fmt(eta) })}`}</span>
      </div>
    </div>
  );
}

const COMPARE_DISPLAY_FILES_KEY = "device.compareFiles";

export function DeviceDialog({ onClose }: { onClose: () => void }) {
  const [network, setNetwork] = useState(false);
  return network ? <NetworkDeviceDialog onClose={onClose} onSerial={() => setNetwork(false)} />
    : <SerialDeviceDialog onClose={onClose} onNetwork={() => setNetwork(true)} />;
}

function SerialDeviceDialog({ onClose, onNetwork }: { onClose: () => void; onNetwork: () => void }) {
  const { t } = useTranslation();
  const api = useStore((s) => s.api)!;
  const baudDefault = useStore((s) => s.project?.display.baud ?? 115200);
  const [ports, setPorts] = useState<{ port: string; description: string }[] | null>(null);
  const [preferred, setPreferred] = useState("");
  const [baud, setBaud] = useState(baudDefault);
  const [info, setInfo] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState<null | "test" | "upload">(null);
  const [err, setErr] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [compareFiles, setCompareFiles] = useState(false);
  const [includeFonts, setIncludeFonts] = useState(true);
  const [result, setResult] = useState<{ uploaded: string[]; skipped?: string[]; note?: string } | null>(null);
  const [progress, setProgress] = useState<UploadProgress | null>(null);

  const port = preferredPort(preferred, ports);
  const refresh = () => {
    setPorts(null);
    api.tool<{ port: string; description: string }[]>("list_serial_ports")
      .then(setPorts)
      .catch((e) => { setPorts([]); setErr(errText(e)); });
  };
  useEffect(() => {
    let active = true;
    void Promise.all([
      bridge.settingsGet(DEVICE_CONNECTION_KEY).catch(() => null),
      bridge.settingsGet(COMPARE_DISPLAY_FILES_KEY).catch(() => false),
    ]).then(([value, compare]) => {
      if (!active) return;
      const saved = deviceConnection(value);
      if (saved.port) setPreferred(saved.port);
      if (saved.baud) setBaud(saved.baud);
      setCompareFiles(compare === true);
      refresh();
    });
    return () => { active = false; };
  }, []);

  const remember = (port: string, baud: number) => {
    if (port) setPreferred(port);
    void bridge.settingsSet(DEVICE_CONNECTION_KEY, { port, baud }).catch(() => undefined);
  };

  const test = async () => {
    setBusy("test"); setErr(null); setInfo(null);
    try {
      setInfo(await api.tool("device_info", { port, baud }));
      remember(port, baud);
    } catch (e) { setErr(errText(e)); }
    setBusy(null);
  };
  const upload = async () => {
    setBusy("upload"); setErr(null); setResult(null); setProgress(null);
    // skip finished states: before the backend starts, the endpoint still reports the previous upload
    const timer = setInterval(() => {
      api.uploadProgress().then((pr) => { if (!["idle", "done", "error"].includes(pr.phase)) setProgress(pr); }).catch(() => undefined);
    }, 500);
    try {
      await useStore.getState().flushSave();
      setResult(await api.tool("device_upload", { port, baud, confirm: true, compare_files: compareFiles, include_fonts: includeFonts }));
      remember(port, baud);
      setConfirm(false);
    } catch (e) { setErr(errText(e)); }
    clearInterval(timer);
    setProgress(null);
    setBusy(null);
  };

  return (
    <Modal title={t("device.title")} onClose={() => !busy && onClose()} width={600}
      footer={<button className="btn" onClick={onClose} disabled={!!busy}>{t("common.close")}</button>}>
      <div className="form-col">
        <div className="seg">
          <button className="on">USB / UART</button>
          <button disabled={!!busy} onClick={onNetwork}>Wi-Fi ESP32</button>
        </div>
        <div className="field">
          <span>{t("device.port")}</span>
          <div className="row gap">
            <select className="grow" value={port} disabled={!ports?.length || !!busy} onChange={(e) => {
              const next = e.target.value;
              remember(next, baud);
            }}>
              {ports === null && <option>{t("common.loading")}</option>}
              {ports?.length === 0 && <option value="">{t("device.noPorts")}</option>}
              {!!ports?.length && !port && <option value="" disabled>{t("device.selectPort")}</option>}
              {ports?.map((p) => <option key={p.port} value={p.port}>{p.port} — {p.description}</option>)}
            </select>
            <button className="icon-btn" title={t("device.refresh")} disabled={ports === null || !!busy} onClick={refresh}><Icon name="refresh" /></button>
          </div>
        </div>
        <label className="field">
          <span>{t("device.baud")}</span>
          <select value={baud} disabled={ports === null || !!busy} onChange={(e) => {
            const next = Number(e.target.value);
            setBaud(next);
            remember(preferred || port, next);
          }}>
            {(DEVICE_BAUD_RATES.includes(baud) ? DEVICE_BAUD_RATES : [...DEVICE_BAUD_RATES, baud]).map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </label>
        <div className="row gap">
          <button className="btn" disabled={!port || !!busy} onClick={test}><Icon name="plug" /> {busy === "test" ? t("device.testing") : t("device.test")}</button>
        </div>
        {info && (
          <div className="alert ok">
            <Icon name="check" /> {t("device.connected")}
            <dl className="specs">{Object.entries(info).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{String(v)}</dd></Fragment>)}</dl>
          </div>
        )}
        <div className="danger-zone">
          <h4><Icon name="warning" /> {t("device.uploadTitle")}</h4>
          <p>{t("device.uploadWarning")}</p>
          <label className="check" title={t("device.includeFontsHint")}>
            <input type="checkbox" checked={includeFonts} disabled={ports === null || !!busy}
              onChange={e => setIncludeFonts(e.target.checked)} /> {t("device.includeFonts")}
          </label>
          <label className="check" title={t("device.compareFilesHint")}>
            <input type="checkbox" checked={compareFiles} disabled={ports === null || !!busy} onChange={(e) => {
              const next = e.target.checked;
              setCompareFiles(next);
              void bridge.settingsSet(COMPARE_DISPLAY_FILES_KEY, next).catch(() => undefined);
            }} /> {t("device.compareFiles")}
          </label>
          <label className="check">
            <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> {t("device.confirm")}
          </label>
          <button className="btn danger" disabled={!port || !confirm || !!busy} onClick={upload}>
            <Icon name="upload" /> {busy === "upload" ? t("device.uploading") : t("device.upload")}
          </button>
          {busy === "upload" && <UploadBar p={progress} />}
        </div>
        {err && <div className="alert error">{err}</div>}
        {result && (
          <div className="alert ok">
            <div><Icon name="check" /> {t("device.uploaded")}</div>
            <ul className="mono small">{result.uploaded.map((l) => <li key={l}>{l}</li>)}</ul>
            {!!result.skipped?.length && <div className="muted small">{t("device.skipped", { files: result.skipped.join(", ") })}</div>}
            {result.note && <div className="muted small">{result.note}</div>}
          </div>
        )}
      </div>
    </Modal>
  );
}
