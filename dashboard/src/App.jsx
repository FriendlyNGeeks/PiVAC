import { useEffect, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleHelp,
  Clock3,
  Cpu,
  ExternalLink,
  Fan,
  FlaskConical,
  Gauge,
  LayoutDashboard,
  Radio,
  Server,
  ShieldCheck,
  ShieldAlert,
  Monitor,
  SlidersHorizontal,
  Terminal,
  Thermometer,
  Waves,
  WifiOff,
  X,
} from "lucide-react";
import { useController } from "./useController";

const COLORS = ["#62dcb5", "#65c9f1", "#acaaed", "#e9bd76"];
const decimal = (value) => (value == null ? "—" : value.toFixed(1));
const clock = (value) =>
  new Date(value * 1000).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
const duration = (value) =>
  value < 60
    ? `${Math.floor(value)}s`
    : `${Math.floor(value / 60)}m ${Math.floor(value % 60)}s`;
const hostUptime = (value) => {
  if (value == null) return "—";
  const days = Math.floor(value / 86400);
  const hours = Math.floor((value % 86400) / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  return days
    ? `${days}d ${hours}h ${minutes}m`
    : hours
      ? `${hours}h ${minutes}m`
      : `${minutes}m ${Math.floor(value % 60)}s`;
};
const pointsFor = (history, start, span, width, height, min, max) => {
  let paths = [],
    current = [];
  for (const point of history) {
    if (point.timestamp < start) continue;
    if (point.temperature_c == null) {
      if (current.length) paths.push(current.join(" "));
      current = [];
      continue;
    }
    current.push(
      `${current.length ? "L" : "M"}${(((point.timestamp - start) / span) * width).toFixed(1)},${(height - ((point.temperature_c - min) / (max - min)) * height).toFixed(1)}`,
    );
  }
  if (current.length) paths.push(current.join(" "));
  return paths.join(" ");
};

function Sparkline({ node, color, now }) {
  const values = node.history
    .filter((p) => p.temperature_c != null)
    .map((p) => p.temperature_c);
  const min = values.length ? Math.min(...values) - 2 : 30;
  const max = values.length ? Math.max(...values) + 2 : 60;
  const path = pointsFor(node.history, now - 600, 600, 320, 44, min, max);
  return (
    <svg
      className="sparkline"
      viewBox="0 0 320 44"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path
        d={path}
        fill="none"
        stroke={color}
        strokeWidth="1.5"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

function NodeCard({ node, index, now, connected, pending, send }) {
  const [draft, setDraft] = useState(node.manual_percent);
  useEffect(() => {
    setDraft(node.manual_percent);
  }, [node.manual_percent, node.override]);
  const disabled = !connected || !node.channels.length || pending;
  const fresh = node.status === "online";
  const color = COLORS[index % COLORS.length];
  const values = node.history
    .filter((point) => point.temperature_c != null)
    .map((point) => point.temperature_c);
  const max = values.length ? Math.max(...values) : null;
  const channel = node.channels.length
    ? `CH ${node.channels.map((n) => String(n).padStart(2, "0")).join(" + ")}`
    : "NO FAN ASSIGNED";
  const command = (enabled, percent) =>
    send({ type: "set_override", node_id: node.id, enabled, percent });
  return (
    <article
      className={`node-card ${node.safety_forced ? "safety-card" : ""}`}
      style={{ "--node-color": color }}
    >
      <div className="node-card-top">
        <div className="node-number">{String(index + 1).padStart(2, "0")}</div>
        <span className={`status-tag ${fresh ? "good" : "warning"}`}>
          <i />
          {fresh ? "REPORTING" : node.status.toUpperCase()}
        </span>
      </div>
      <div className="node-name-row">
        <h3>{node.name}</h3>
        <Server size={16} />
      </div>
      <div className="node-address mono">
        {node.address}
        <span>{node.label}</span>
      </div>
      <div className="node-readings">
        <div>
          <span className="eyebrow">CPU / SOC</span>
          <strong className={!fresh ? "warning-text" : ""}>
            {fresh ? decimal(node.temperature_c) : "—"}
            <small>°C</small>
          </strong>
        </div>
        <div>
          <span className="eyebrow">FAN OUTPUT</span>
          <strong>
            {node.pwm ?? "—"}
            <small>%</small>
            <Fan
              size={19}
              className={node.pwm > 0 && connected ? "fan-spinning" : ""}
              style={{ animationDuration: `${10 - (node.pwm ?? 0) / 12}s` }}
            />
          </strong>
        </div>
      </div>
      <div className="spark-wrap">
        <Sparkline node={node} color={color} now={now} />
        <div className="spark-meta">
          <span>10 MIN TREND</span>
          <span>PEAK {decimal(max)}°</span>
        </div>
      </div>
      <div className="output-track">
        <span
          style={{
            width: `${node.pwm ?? 0}%`,
            background: node.safety_forced ? "#e9bd76" : color,
          }}
        />
      </div>
      <div className="node-control">
        <div className="override-row">
          <span>
            <SlidersHorizontal size={14} />
            Manual override
          </span>
          <button
            type="button"
            role="switch"
            aria-checked={node.override}
            aria-label={`Manual override for ${node.name}`}
            disabled={disabled}
            className={`toggle ${node.override ? "on" : ""}`}
            onClick={() =>
              command(!node.override, node.override ? draft : (node.pwm ?? 50))
            }
          >
            <span />
          </button>
        </div>
        <div className="slider-row">
          <input
            aria-label={`Target fan speed for ${node.name}`}
            type="range"
            min="0"
            max="100"
            step="1"
            value={draft}
            disabled={disabled || !node.override}
            onChange={(e) => setDraft(Number(e.target.value))}
          />
          <div className="percent-input">
            <input
              type="number"
              min="0"
              max="100"
              aria-label={`Fan percentage for ${node.name}`}
              value={draft}
              disabled={disabled || !node.override}
              onChange={(e) =>
                setDraft(Math.max(0, Math.min(100, Number(e.target.value))))
              }
            />
            <span>%</span>
          </div>
        </div>
        <div className="control-footer">
          <span
            className={`mode-label ${node.safety_forced ? "warning-text" : node.override ? "manual-text" : ""}`}
          >
            {node.safety_forced ? (
              <ShieldAlert size={12} />
            ) : node.override ? (
              <SlidersHorizontal size={12} />
            ) : (
              <ShieldCheck size={12} />
            )}
            {pending
              ? "Awaiting controller…"
              : node.safety_forced
                ? "SAFETY FORCED · 100%"
                : !node.channels.length
                  ? "MONITOR ONLY"
                  : node.override
                    ? `MANUAL · TARGET ${node.manual_percent}%`
                    : "AUTOMATIC CONTROL"}
          </span>
          {node.override && (
            <button
              className="apply-button"
              disabled={disabled || draft === node.manual_percent}
              onClick={() => command(true, draft)}
            >
              Apply <ChevronRight size={12} />
            </button>
          )}
        </div>
        {node.safety_forced && (
          <p className="safety-note">
            {node.safety_reason}
            {node.override ? " · Manual target held until safe." : ""}
          </p>
        )}
        {node.shared_channel_limited && (
          <p className="safety-note">
            Shared channel: higher demand takes priority.{" "}
            {Object.entries(node.channel_outputs ?? {})
              .map(([channel, output]) => `CH ${channel}: ${output ?? "—"}%`)
              .join(" · ")}
          </p>
        )}
      </div>
      <div className="node-bottom mono">
        <span>{channel}</span>
        <span className={!fresh ? "warning-text" : ""}>
          <i className="tiny-dot" />
          {node.age_seconds == null
            ? "NO READING"
            : `${Math.round(node.age_seconds)}s AGO`}
        </span>
      </div>
    </article>
  );
}

function HistoryChart({ nodes, now }) {
  const [range, setRange] = useState(600);
  const [hidden, setHidden] = useState(new Set());
  const [hover, setHover] = useState(null);
  const start = now - range;
  const allValues = nodes.flatMap((node) =>
    node.history
      .filter((p) => p.timestamp >= start && p.temperature_c != null)
      .map((p) => p.temperature_c),
  );
  const min = Math.min(
    30,
    Math.floor((Math.min(...allValues, 35) - 5) / 10) * 10,
  );
  const max = Math.max(
    70,
    Math.ceil((Math.max(...allValues, 60) + 5) / 10) * 10,
  );
  const grid = Array.from({ length: 5 }, (_, i) => min + ((max - min) * i) / 4);
  const hoveredTime = hover == null ? null : start + hover * range;
  const toggle = (id) =>
    setHidden((old) => {
      const next = new Set(old);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <section className="panel history-panel" id="telemetry">
      <div className="panel-heading">
        <div>
          <span className="section-kicker">
            <Waves size={14} />
            THERMAL TELEMETRY
          </span>
          <h2>
            Temperature history<span>°C</span>
          </h2>
        </div>
        <div className="range-buttons" aria-label="History time range">
          {[
            [120, "2m"],
            [300, "5m"],
            [600, "10m"],
          ].map(([seconds, label]) => (
            <button
              key={seconds}
              className={range === seconds ? "active" : ""}
              onClick={() => setRange(seconds)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="chart-legend">
        {nodes.map((node, index) => (
          <button
            key={node.id}
            className={hidden.has(node.id) ? "muted" : ""}
            onClick={() => toggle(node.id)}
            aria-pressed={!hidden.has(node.id)}
          >
            <i style={{ background: COLORS[index % COLORS.length] }} />
            {node.label}
            <span>
              {node.status === "online" ? decimal(node.temperature_c) : "—"}°
            </span>
          </button>
        ))}
      </div>
      <div className="chart-area" onMouseLeave={() => setHover(null)}>
        <div className="chart-y-labels">
          {[...grid].reverse().map((value) => (
            <span key={value}>{Math.round(value)}°</span>
          ))}
        </div>
        <div
          className="chart-plot"
          onMouseMove={(event) => {
            const bounds = event.currentTarget.getBoundingClientRect();
            setHover(
              Math.max(
                0,
                Math.min(1, (event.clientX - bounds.left) / bounds.width),
              ),
            );
          }}
        >
          <svg
            viewBox="0 0 1000 240"
            preserveAspectRatio="none"
            role="img"
            aria-label={`Temperature history for ${nodes.length} nodes over the last ${range / 60} minutes`}
          >
            <defs>
              {nodes.map((node, i) => (
                <linearGradient
                  id={`fade-${i}`}
                  key={node.id}
                  x1="0"
                  y1="0"
                  x2="0"
                  y2="1"
                >
                  <stop
                    offset="0%"
                    stopColor={COLORS[i % 4]}
                    stopOpacity=".09"
                  />
                  <stop
                    offset="100%"
                    stopColor={COLORS[i % 4]}
                    stopOpacity="0"
                  />
                </linearGradient>
              ))}
            </defs>
            {grid.map((value) => (
              <line
                key={value}
                x1="0"
                x2="1000"
                y1={240 - ((value - min) / (max - min)) * 240}
                y2={240 - ((value - min) / (max - min)) * 240}
                className="chart-grid"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {[0, 200, 400, 600, 800, 1000].map((x) => (
              <line
                key={x}
                x1={x}
                x2={x}
                y1="0"
                y2="240"
                className="chart-grid vertical"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            <line
              x1="0"
              x2="1000"
              y1={240 - ((59 - min) / (max - min)) * 240}
              y2={240 - ((59 - min) / (max - min)) * 240}
              className="threshold"
              vectorEffect="non-scaling-stroke"
            />
            {nodes.map((node, i) =>
              hidden.has(node.id) ? null : (
                <g key={node.id}>
                  <path
                    d={pointsFor(
                      node.history,
                      start,
                      range,
                      1000,
                      240,
                      min,
                      max,
                    )}
                    stroke={COLORS[i % 4]}
                    strokeWidth="2"
                    fill="none"
                    vectorEffect="non-scaling-stroke"
                  />
                </g>
              ),
            )}
            {hover != null && (
              <line
                x1={hover * 1000}
                x2={hover * 1000}
                y1="0"
                y2="240"
                stroke="#82918d"
                strokeDasharray="3 4"
                vectorEffect="non-scaling-stroke"
              />
            )}
          </svg>
          <span
            className="threshold-label"
            style={{ top: `${(1 - (59 - min) / (max - min)) * 100}%` }}
          >
            59° SAFETY
          </span>
          {!allValues.length && (
            <div className="chart-empty">
              History appears as readings arrive.
            </div>
          )}
          {hoveredTime != null && (
            <div
              className="chart-tooltip"
              style={{ left: `${Math.min(76, hover * 100)}%` }}
            >
              <b>{clock(hoveredTime)}</b>
              {nodes
                .filter((node) => !hidden.has(node.id))
                .map((node) => {
                  const point = node.history.reduce(
                    (best, p) =>
                      !best ||
                      Math.abs(p.timestamp - hoveredTime) <
                        Math.abs(best.timestamp - hoveredTime)
                        ? p
                        : best,
                    null,
                  );
                  return (
                    <span key={node.id}>
                      {node.label}
                      <strong>
                        {point && Math.abs(point.timestamp - hoveredTime) < 20
                          ? decimal(point.temperature_c)
                          : "—"}
                        °
                      </strong>
                    </span>
                  );
                })}
            </div>
          )}
        </div>
      </div>
      <div className="chart-x-labels">
        {[0, 1, 2, 3, 4, 5].map((n) => (
          <span key={n}>
            {n === 5 ? "NOW" : clock(start + (n * range) / 5)}
          </span>
        ))}
      </div>
      <div className="panel-bottom">
        <span>
          <i className="tiny-dot" />
          VOLATILE BUFFER · 10 MINUTES
        </span>
        <span>
          Latest reading drives fan policy <CircleHelp size={12} />
        </span>
      </div>
    </section>
  );
}

function EventLog({ events, now }) {
  return (
    <section className="panel event-panel" id="events">
      <div className="panel-heading">
        <div>
          <span className="section-kicker">
            <Terminal size={14} />
            CONTROLLER JOURNAL
          </span>
          <h2>Recent activity</h2>
        </div>
        <span className="count-badge">{events.length}</span>
      </div>
      <div className="events-list">
        {events.length ? (
          events.slice(0, 6).map((event, index) => (
            <div className="event" key={`${event.timestamp}-${index}`}>
              <div
                className={`event-icon ${event.kind === "danger" ? "danger" : ""}`}
              >
                {event.kind === "danger" ? (
                  <ShieldAlert size={14} />
                ) : event.kind === "demo" ? (
                  <FlaskConical size={14} />
                ) : (
                  <Check size={14} />
                )}
              </div>
              <div>
                <p>{event.message}</p>
                <span className="mono">
                  {Math.max(0, Math.round(now - event.timestamp)) < 3
                    ? "JUST NOW"
                    : `${duration(Math.max(0, now - event.timestamp))} AGO`}
                </span>
              </div>
            </div>
          ))
        ) : (
          <div className="empty-events">
            <ShieldCheck size={24} />
            <p>No control events yet.</p>
            <span>Changes and sensor recovery appear here.</span>
          </div>
        )}
      </div>
      <div className="journal-note">
        <ShieldCheck size={16} />
        <p>
          Safety takes priority.
          <span>
            Invalid, stale or hot readings force full output—even in manual
            mode.
          </span>
        </p>
      </div>
    </section>
  );
}

function TftMirror({ frame, connected, demo, pending, send }) {
  return (
    <section className="panel tft-panel">
      <div className="panel-heading">
        <div>
          <span className="section-kicker">
            <Monitor size={14} />
            PHYSICAL DISPLAY
          </span>
          <h2>TFT live mirror</h2>
        </div>
      </div>
      <div className="tft-content">
        <div className="tft-bezel">
          <div
            className="tft-screen"
            style={{
              aspectRatio:
                frame?.width && frame?.height
                  ? `${frame.width}/${frame.height}`
                  : "135/240",
            }}
          >
            {connected && frame?.available && frame.data_url ? (
              <img
                src={frame.data_url}
                width={frame.width}
                height={frame.height}
                alt={
                  demo
                    ? "Simulated TFT framebuffer rendered by the shared PiVAC display renderer"
                    : "Exact rendered PiVAC TFT framebuffer, including text, colors and rotation"
                }
              />
            ) : (
              <div className="tft-unavailable">
                <Monitor size={20} />
                <span>{!connected ? "DISCONNECTED" : "FRAME UNAVAILABLE"}</span>
              </div>
            )}
          </div>
          <i className={connected && frame?.awake ? "lit" : ""} />
        </div>
        <div className="tft-details">
          <div>
            <span>{demo ? "DEMO FRAMEBUFFER" : "SHARED FRAMEBUFFER"}</span>
            <b className={frame?.awake ? "" : "warning-text"}>
              {frame?.awake == null
                ? "UNAVAILABLE"
                : frame.awake
                  ? "TFT AWAKE"
                  : "TFT ASLEEP"}
            </b>
          </div>
          <p>
            {frame?.available
              ? `${frame.width} × ${frame.height} px · RGB565 · ${frame.rotation}°`
              : "Waiting for a rendered display frame"}
          </p>
          {frame?.countdown != null && (
            <p className="warning-text">
              Shutdown countdown: {frame.countdown}s
            </p>
          )}
          <span className="tft-caption">
            {demo
              ? "Shared renderer, simulated values."
              : "Shared pixels, text, colors and rotation."}{" "}
            Mirror stays live while the TFT sleeps.
          </span>
          {demo && (
            <button
              disabled={!connected || pending.__tft__}
              onClick={() =>
                send({
                  type: "demo_display",
                  node_id: "__tft__",
                  awake: frame?.awake === false,
                })
              }
            >
              {frame?.awake === false
                ? "Wake demo display"
                : "Test display sleep"}
              <ChevronRight size={11} />
            </button>
          )}
        </div>
      </div>
    </section>
  );
}

export default function App() {
  const {
    status,
    frame,
    connection,
    lastMessage,
    notice,
    setNotice,
    pending,
    send,
  } = useController();
  const [tick, setTick] = useState(Date.now());
  const [active, setActive] = useState("overview");
  useEffect(() => {
    const timer = setInterval(() => setTick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const nodes = status?.nodes ?? [];
  const demo = status?.mode === "demo";
  const connected = connection === "connected" && tick - lastMessage < 5000;
  const freshNodes = nodes.filter(
    (node) =>
      node.status === "online" && node.age_seconds <= node.max_age_seconds,
  );
  const temperatures = freshNodes
    .map((node) => node.temperature_c)
    .filter((value) => value != null);
  const average = temperatures.length
    ? temperatures.reduce((a, b) => a + b, 0) / temperatures.length
    : null;
  const hottest = [...freshNodes].sort(
    (a, b) => b.temperature_c - a.temperature_c,
  )[0];
  const commanded = nodes.filter((node) => node.pwm != null);
  const meanPwm = commanded.length
    ? Math.round(
        commanded.reduce((a, node) => a + node.pwm, 0) / commanded.length,
      )
    : null;
  const safety = nodes.filter((node) => node.safety_forced).length;
  const manual = nodes.filter((node) => node.override).length;
  const now = status?.server_time ?? Date.now() / 1000;
  const host = status?.controller;
  const hostFresh =
    connected && host?.sampled_at != null && now - host.sampled_at <= 5;
  const hostTemperatureAvailable =
    hostFresh && host.temperature_status === "online";
  const failedDemo = status?.demo_faults?.includes("WATCHTOWER");
  const nav = [
    ["overview", LayoutDashboard, "Overview"],
    ["nodes", Server, "Nodes"],
    ["telemetry", Activity, "Telemetry"],
    ["events", Terminal, "Activity log"],
  ];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#overview" aria-label="PiVAC overview">
          <span className="brand-icon">
            <Fan size={24} />
          </span>
          <span>
            PiVAC<small>THERMAL CONTROL</small>
          </span>
        </a>
        <span className="nav-label mono">WORKSPACE</span>
        <nav>
          {nav.map(([id, Icon, label]) => (
            <a
              href={`#${id}`}
              key={id}
              className={active === id ? "active" : ""}
              onClick={() => setActive(id)}
            >
              <Icon size={17} />
              <span>{label}</span>
              {id === "nodes" && <small>{nodes.length}</small>}
              {active === id && <i />}
            </a>
          ))}
        </nav>
        <div className="sidebar-system">
          <span className="nav-label mono">CONTROL PLANE</span>
          <div>
            <Radio size={16} />
            <span>
              PiVAC controller
              <small>
                {demo ? "Local simulator" : "Same-origin connection"}
              </small>
            </span>
          </div>
          <p>
            <i className={`tiny-dot ${connected ? "" : "offline"}`} />
            {connected ? "WebSocket connected" : "Reconnecting to controller"}
          </p>
          <div className="connection-lines">
            <span>BROWSER</span>
            <span className="line" />
            <span>PiVAC</span>
          </div>
          <p className="sidebar-hint">
            One connection.
            <br />
            All nodes, through PiVAC.
          </p>
        </div>
        <div className="sidebar-footer">
          <div>
            <span className="small-fan">
              <Fan size={15} />
            </span>
            <span>Built to keep your cool.</span>
          </div>
          <span className="mono">PIVAC / CONTROL SYSTEM v1</span>
        </div>
      </aside>
      <main id="overview">
        <header className="topbar">
          <div className="breadcrumb">
            <Server size={14} />
            <span>SYSTEMS</span>
            <ChevronRight size={12} />
            <strong>RACK 01</strong>
          </div>
          <div className="topbar-right">
            <span
              className={`connection-badge ${connected ? "" : "disconnected"}`}
            >
              <i />
              {connected ? "CONTROLLER ONLINE" : connection.toUpperCase()}
            </span>
            <span className="topbar-divider" />
            <span className="mono time-label">
              {clock(tick / 1000)} <span>LOCAL</span>
            </span>
          </div>
        </header>
        <div className="main-content">
          <section className="page-heading">
            <div>
              <span className="section-kicker">RACK THERMAL MANAGEMENT</span>
              <h1>
                Cooling, under control<span>.</span>
              </h1>
              <p>Your nodes. Their temperatures. Every fan in sync.</p>
            </div>
            <a
              className="json-link"
              href="/api/status"
              target="_blank"
              rel="noreferrer"
            >
              <span className="mono">{"{ }"}</span> Status API{" "}
              <ExternalLink size={13} />
            </a>
          </section>
          <section className="host-strip" aria-label="PiVAC host metrics">
            <span className="host-identity">
              <Server size={14} />
              PiVAC host
            </span>
            <div>
              <Cpu size={14} />
              <span>
                CPU / SOC
                <strong>
                  {hostTemperatureAvailable ? decimal(host.temperature_c) : "—"}
                  <small>°C</small>
                </strong>
              </span>
            </div>
            <div>
              <Clock3 size={14} />
              <span>
                SYSTEM UPTIME
                <strong>
                  {hostFresh ? hostUptime(host.uptime_seconds) : "—"}
                </strong>
              </span>
            </div>
            <span
              className={`host-live ${hostTemperatureAvailable ? "" : "warning-text"}`}
            >
              <i className="tiny-dot" />
              {demo
                ? "SIMULATED"
                : !hostFresh
                  ? "AWAITING HOST"
                  : hostTemperatureAvailable
                    ? "LIVE"
                    : "SENSOR UNAVAILABLE"}
            </span>
          </section>
          <div className={`environment-banner ${demo ? "demo" : "live"}`}>
            <div>
              <FlaskConical size={17} />
              <strong>{demo ? "SIMULATION MODE" : "LIVE CONTROLLER"}</strong>
              <span>
                {demo
                  ? "Generated telemetry. No real fans are being controlled."
                  : "Commands apply to configured fan channels on this PiVAC host."}
              </span>
            </div>
            {demo && (
              <button
                disabled={!connected || pending.WATCHTOWER}
                onClick={() =>
                  send({
                    type: "demo_fault",
                    node_id: "WATCHTOWER",
                    enabled: !failedDemo,
                  })
                }
              >
                {failedDemo ? "Restore sensor" : "Test sensor loss"}
                <ArrowUpRight size={14} />
              </button>
            )}
          </div>
          {!connected && (
            <div className="disconnect-banner" role="alert">
              <WifiOff size={16} />
              {status
                ? "Controller connection interrupted. Showing the last received snapshot; controls are locked."
                : "Connecting to PiVAC. Waiting for the first controller snapshot…"}
            </div>
          )}
          <section className="metrics-grid" aria-label="Rack snapshot">
            <div className="metric">
              <div className="metric-label">
                <span>AVERAGE TEMPERATURE</span>
                <Thermometer size={16} />
              </div>
              <div className="metric-value">
                {decimal(average)}
                <span>°C</span>
                <div className="metric-trend">
                  <Waves size={14} />
                </div>
              </div>
              <p>Across {temperatures.length} reporting nodes</p>
            </div>
            <div className="metric">
              <div className="metric-label">
                <span>HOTTEST NODE</span>
                <Cpu size={16} />
              </div>
              <div className="metric-value">
                {decimal(hottest?.temperature_c)}
                <span>°C</span>
                <small className="metric-chip">{hottest?.label ?? "—"}</small>
              </div>
              <p>
                {hottest
                  ? `${decimal(59 - hottest.temperature_c)}° below safety threshold`
                  : "Waiting for valid telemetry"}
              </p>
            </div>
            <div className="metric">
              <div className="metric-label">
                <span>MEAN FAN COMMAND</span>
                <Fan size={16} />
              </div>
              <div className="metric-value">
                {meanPwm ?? "—"}
                <span>%</span>
                <div className="mini-bars">
                  {nodes.map((node, i) => (
                    <i
                      key={node.id}
                      style={{
                        height: `${Math.max(4, ((node.pwm ?? 0) / 100) * 27)}px`,
                        background: COLORS[i % 4],
                      }}
                    />
                  ))}
                </div>
              </div>
              <p>
                PWM duty cycle · {manual ? `${manual} manual` : "all automatic"}
              </p>
            </div>
            <div className="metric">
              <div className="metric-label">
                <span>NODES REPORTING</span>
                <Radio size={16} />
              </div>
              <div className="metric-value">
                {freshNodes.length}
                <span className="slash">/ {nodes.length || "—"}</span>
                <span
                  className={`health-label ${safety ? "warning-text" : ""}`}
                >
                  <i />
                  {safety ? `${safety} SAFETY` : "HEALTHY"}
                </span>
              </div>
              <p>
                {safety
                  ? "Full-output safety policy active"
                  : "All systems within operating range"}
              </p>
            </div>
          </section>
          <section id="nodes" className="nodes-section">
            <div className="section-header">
              <div>
                <h2>Node overview</h2>
                <span className="count-badge">{nodes.length}</span>
                <span className="section-description">
                  CPU / SoC sensors & fan commands
                </span>
              </div>
              <span className="refresh-label mono">
                <i className="tiny-dot" />
                {status
                  ? `POLLING EVERY ${status.poll_interval_seconds}s`
                  : "WAITING FOR DATA"}
              </span>
            </div>
            <div className="node-grid">
              {nodes.map((node, index) => (
                <NodeCard
                  key={node.id}
                  node={node}
                  index={index}
                  now={now}
                  connected={connected}
                  pending={pending[node.id]}
                  send={send}
                />
              ))}
              {!nodes.length &&
                [0, 1, 2, 3].map((index) => (
                  <div key={index} className="node-card skeleton">
                    <Server size={24} />
                    <span>Waiting for controller</span>
                  </div>
                ))}
            </div>
          </section>
          <div className="telemetry-layout">
            <HistoryChart nodes={nodes} now={now} />
            <TftMirror
              frame={frame}
              connected={connected}
              demo={demo}
              pending={pending}
              send={send}
            />
            <EventLog events={status?.events ?? []} now={now} />
          </div>
          <footer className="main-footer">
            <span>
              <ShieldCheck size={13} />
              Controller-owned safety. Human-friendly control.
            </span>
            <span className="mono">
              PWM COMMANDS · NO TACHOMETER / RPM DATA
            </span>
          </footer>
        </div>
      </main>
      {notice && (
        <div role="status" className={`toast ${notice.kind}`}>
          <span>
            {notice.kind === "success" ? (
              <Check size={18} />
            ) : (
              <ShieldAlert size={18} />
            )}
          </span>
          <p>{notice.text}</p>
          <button
            aria-label="Dismiss notification"
            onClick={() => setNotice(null)}
          >
            <X size={15} />
          </button>
        </div>
      )}
    </div>
  );
}
