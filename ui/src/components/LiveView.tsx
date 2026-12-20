import { useRef, useState, type FormEvent, type KeyboardEvent, type MouseEvent } from "react";
import { evidenceUrl, post } from "../lib/api";
import { useScreencast } from "../lib/screencast";
import { useI18n } from "../lib/i18n";
import { Icon } from "./Icon";

const KEYS = ["Enter", "Tab", "Backspace", "Escape"] as const;
/** Keys the daemon presses on the page (``RunInput.key``); other keys with a single character are typed. */
const PRESSABLE = new Set<string>([...KEYS, "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]);

interface Props {
  runId: string;
  /** The run is open (running, paused or waiting): stream the browser. */
  active: boolean;
  paused: boolean;
  /** Shown until the first frame arrives (or when the live view is not available). */
  fallbackRef: string | null;
  lastInput?: { ok: boolean; detail: string } | null;
}

export function fitWidth(size: { width: number; height: number }, viewportHeight = window.innerHeight): number {
  if (!size.height || !viewportHeight) return size.width;
  return Math.min(size.width, Math.round((viewportHeight * 0.75 * size.width) / size.height));
}

/** The run's browser, live; while the run is paused the tester may take over with clicks and typing. */
export function LiveView({ runId, active, paused, fallbackRef, lastInput = null }: Props) {
  const { t, tn } = useI18n();
  const canvas = useRef<HTMLCanvasElement | null>(null);
  const cast = useScreencast(runId, active, canvas);
  const [takeOver, setTakeOver] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const driving = takeOver && paused;
  const hasFrames = cast.frames > 0;

  const send = async (body: Record<string, unknown>) => {
    setError(null);
    try {
      await post(`/api/runs/${encodeURIComponent(runId)}/input`, body);
    } catch (exc) {
      setError((exc as Error).message);
    }
  };

  const onClick = (event: MouseEvent<HTMLCanvasElement>) => {
    if (!driving) return;
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const x = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    const y = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
    event.currentTarget.parentElement?.focus();  // so the keys pressed next go to the page
    void send({ kind: "click", x, y });
  };

  /** While driving, keys pressed on the focused live view go to the page: characters are typed, the keys the daemon
   * knows are pressed. Shortcuts with Ctrl, Cmd or Alt stay with the tester UI. */
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!driving || event.ctrlKey || event.metaKey || event.altKey) return;
    if (PRESSABLE.has(event.key)) {
      event.preventDefault();
      void send({ kind: "key", key: event.key });
    } else if (event.key.length === 1) {
      event.preventDefault();
      void send({ kind: "type", text: event.key });
    }
  };

  const onType = (event: FormEvent) => {
    event.preventDefault();
    if (!text) return;
    void send({ kind: "type", text });
    setText("");
  };

  const label = cast.state === "live" ? t("run.liveView.live") : cast.state === "ended" ? t("run.liveView.ended") : cast.state === "connecting" || cast.state === "waiting" ? t("run.liveView.connecting") : t("run.shot.latest");
  return (
    <figure className={`live-view${driving ? " live-driving" : ""}`}>
      <figcaption className="shot-head">
        <span>
          {cast.state === "live" ? <span className="live-dot" aria-hidden="true" /> : null}
          {label}
          {hasFrames ? (
            <span className="muted mono small">
              {tn("run.liveView.stats", cast.frames, { fps: cast.fps.toFixed(1) })}
              {cast.size ? ` · ${cast.size.width}×${cast.size.height}` : ""}
            </span>
          ) : null}
        </span>
        {paused ? (
          <button type="button" className={`button button-small${takeOver ? " button-primary" : ""}`} aria-pressed={takeOver} onClick={() => setTakeOver((on) => !on)}>
            <Icon name="hand" size={13} /> {takeOver ? t("run.liveView.stopDriving") : t("run.liveView.takeOver")}
          </button>
        ) : null}
      </figcaption>
      {driving ? (
        <p className="takeover-banner" role="note">
          <Icon name="hand" size={14} /> {t("run.liveView.banner")}
        </p>
      ) : null}
      <div className="live-frame" tabIndex={driving ? 0 : undefined} onKeyDown={onKeyDown} aria-label={driving ? t("run.liveView.keysLabel") : undefined}>
        <canvas
          ref={canvas}
          className="live-canvas"
          hidden={!hasFrames}
          style={cast.size ? { maxWidth: `${fitWidth(cast.size)}px` } : undefined /* a phone's page stays phone-sized, not stretched */}
          onClick={onClick}
          aria-label={driving ? t("run.liveView.clickLabel") : t("run.liveView.label")}
          role="img"
        />
        {!hasFrames ? (
          fallbackRef ? (
            <img src={evidenceUrl(runId, fallbackRef)} alt={t("run.liveView.fallbackAlt")} />
          ) : (
            <div className="shot-empty">{active ? t("run.liveView.waiting") : t("run.liveView.noShot")}</div>
          )
        ) : null}
      </div>
      {driving ? (
        <div className="takeover-controls">
          <form onSubmit={onType} className="takeover-type">
            <label htmlFor="takeover-text" className="visually-hidden">
              {t("run.liveView.typeLabel")}
            </label>
            <input id="takeover-text" value={text} onChange={(event) => setText(event.target.value)} placeholder={t("run.liveView.typePlaceholder")} maxLength={1000} />
            <button type="submit" className="button button-small" disabled={!text}>
              {t("run.liveView.type")}
            </button>
          </form>
          <span className="takeover-keys">
            {KEYS.map((key) => (
              <button key={key} type="button" className="button button-small button-ghost" onClick={() => void send({ kind: "key", key })}>
                {key}
              </button>
            ))}
          </span>
          {error ? <span className="small fail-text">{error}</span> : lastInput ? <span className={`small ${lastInput.ok ? "muted" : "fail-text"}`}>{lastInput.detail}</span> : null}
        </div>
      ) : null}
    </figure>
  );
}
