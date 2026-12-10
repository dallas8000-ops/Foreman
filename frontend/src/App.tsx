import { useCallback, useEffect, useRef, useState } from "react";

type Task = {
  id: number;
  title: string;
  intent: string;
  repo_path: string;
  check_cmd: string;
  status: string;
  proof: string;
  branch: string;
  created_at: string | null;
  runs?: Run[];
};

type Run = {
  id: number;
  task_id: number;
  status: string;
  worktree: string;
  branch: string;
  command: string;
  exit_code: number | null;
  proof: string;
  approved_by: string;
  log?: string;
};

type AgentInfo = { ok: boolean; agent: string; label?: string; voice?: boolean };

type Provider = { key: string; label: string; kind: string; ready: boolean; note: string };

type Providers = { current: string; devin_key_set: boolean; providers: Provider[] };

type NetInfo = {
  lan_enabled: boolean;
  token: string;
  port: number;
  url: string;
  this_pc: boolean;
};

// A phone opens the link once. The token stays in the browser after that.
const fromLink = new URLSearchParams(window.location.search).get("token");
if (fromLink) {
  localStorage.setItem("foreman.token", fromLink);
  window.history.replaceState({}, "", window.location.pathname);
}

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem("foreman.token");
  return token ? { "x-foreman-token": token } : {};
}

type Entry = { task: Task; run: Run | null };

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...init?.headers },
  });
  if (res.status === 403) {
    throw new Error("This device is not paired. Open the link with the token from Foreman on the PC.");
  }
  if (!res.ok) throw new Error((await res.text()) || res.statusText);
  return (await res.json()) as T;
}

const LINE: Record<string, string> = {
  open: "Waiting to start.",
  queued: "Getting its own copy of the repo…",
  running: "Working in its own copy of the repo…",
  awaiting_approval: "The check passed. Your call.",
  done: "You approved it. The branch is ready to merge.",
  failed: "The check did not pass.",
  rejected: "You said no. Nothing was merged.",
  undone: "Started over. The branch and the copy are gone.",
  needs_check: "Devin finished in its own cloud. Check the change yourself.",
  approved: "Approved.",
};

function MicIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      aria-hidden="true"
    >
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0" />
      <path d="M12 18v3" />
    </svg>
  );
}

function tail(text: string | undefined, lines = 10): string {
  if (!text) return "";
  return text
    .split("\n")
    .filter((line) => line.trim().length > 0)
    .slice(-lines)
    .join("\n");
}

export default function App() {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [agent, setAgent] = useState<AgentInfo | null>(null);
  const [message, setMessage] = useState("");
  const [repo, setRepo] = useState(() => localStorage.getItem("foreman.repo") ?? "");
  const [check, setCheck] = useState(() => localStorage.getItem("foreman.check") ?? "npm test");
  const [showSettings, setShowSettings] = useState(() => !localStorage.getItem("foreman.repo"));
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [net, setNet] = useState<NetInfo | null>(null);
  const [showPhone, setShowPhone] = useState(false);
  const [providers, setProviders] = useState<Providers | null>(null);
  const [devinKey, setDevinKey] = useState("");
  const [recording, setRecording] = useState(false);
  const record = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const bottom = useRef<HTMLDivElement | null>(null);

  const load = useCallback(async () => {
    const tasks = await api<Task[]>("/tasks");
    const recent = tasks.slice(0, 12).reverse();
    const loaded = await Promise.all(
      recent.map(async (task) => {
        const detail = await api<Task>(`/tasks/${task.id}`);
        const runs = detail.runs ?? [];
        const last = runs.length ? runs[runs.length - 1] : null;
        const run = last ? await api<Run>(`/runs/${last.id}`) : null;
        return { task: detail, run };
      }),
    );
    setEntries(loaded);
  }, []);

  useEffect(() => {
    load().catch((e: Error) => setError(e.message));
    api<AgentInfo>("/health")
      .then(setAgent)
      .catch((e: Error) => setError(e.message));
    api<NetInfo>("/net")
      .then(setNet)
      .catch(() => setNet(null));
    api<Providers>("/providers")
      .then(setProviders)
      .catch(() => setProviders(null));
  }, [load]);

  useEffect(() => {
    const live = entries.some(
      (entry) => entry.run && (entry.run.status === "running" || entry.run.status === "queued"),
    );
    if (!live) return;
    const timer = window.setTimeout(() => {
      load().catch((e: Error) => setError(e.message));
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [entries, load]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries.length]);

  async function send() {
    const text = message.trim();
    if (!text || busy) return;
    if (!repo.trim()) {
      setShowSettings(true);
      setError("Add the repository folder first.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      await api("/sessions", {
        method: "POST",
        body: JSON.stringify({ message: text, repo_path: repo.trim(), check_cmd: check.trim() }),
      });
      localStorage.setItem("foreman.repo", repo.trim());
      localStorage.setItem("foreman.check", check.trim());
      setMessage("");
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function togglePhone() {
    if (!net) return;
    setError("");
    setNote("");
    try {
      const next = await api<NetInfo>("/net", {
        method: "POST",
        body: JSON.stringify({ enabled: !net.lan_enabled }),
      });
      setNet(next);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function copyLink() {
    if (!net) return;
    setError("");
    try {
      await navigator.clipboard.writeText(net.url);
      setNote("Link copied. Open it on your phone.");
    } catch {
      setNote("Select the link and copy it.");
    }
  }

  async function startVoice() {
    if (record.current) return;
    setError("");
    if (!navigator.mediaDevices?.getUserMedia) {
      setError("This page cannot reach the microphone.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";
      const recorder = new MediaRecorder(stream, { mimeType: mime });
      chunks.current = [];
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunks.current.push(event.data);
      };
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        void hearVoice();
      };
      recorder.start();
      record.current = recorder;
      setRecording(true);
      setNote("Listening. Let go of the key when you finish.");
    } catch {
      setError("Foreman has no microphone. Allow the microphone in Edge, then try again.");
    }
  }

  function stopVoice() {
    const recorder = record.current;
    if (!recorder) return;
    record.current = null;
    setRecording(false);
    if (recorder.state !== "inactive") recorder.stop();
  }

  async function hearVoice() {
    const blob = new Blob(chunks.current, { type: "audio/webm" });
    chunks.current = [];
    if (blob.size < 1200) {
      setNote("That was too short. Hold the key and speak.");
      return;
    }
    setNote("Writing down what you said...");
    try {
      const res = await fetch("/api/voice", {
        method: "POST",
        headers: { "Content-Type": blob.type, ...authHeaders() },
        body: blob,
      });
      if (res.status === 403) {
        throw new Error("This device is not paired. Open the link with the token from Foreman on the PC.");
      }
      if (!res.ok) throw new Error((await res.text()) || res.statusText);
      const data = (await res.json()) as { text: string };
      if (!data.text) {
        setNote("I did not catch that. Hold the key and try again.");
        return;
      }
      setMessage((old) => (old.trim() ? `${old.trimEnd()} ${data.text}` : data.text));
      setNote("");
    } catch (e) {
      setNote("");
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    function down(event: KeyboardEvent) {
      if (event.code !== "AltLeft" && event.code !== "AltRight") return;
      if (event.repeat) return;
      event.preventDefault();
      void startVoice();
    }
    function up(event: KeyboardEvent) {
      if (event.code !== "AltLeft" && event.code !== "AltRight") return;
      event.preventDefault();
      stopVoice();
    }
    function away() {
      stopVoice();
    }
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", away);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", away);
    };
  });

  async function chooseAgent(key: string) {
    setError("");
    setNote("");
    try {
      setProviders(
        await api<Providers>("/providers/agent", {
          method: "POST",
          body: JSON.stringify({ agent: key }),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function saveDevinKey() {
    setError("");
    setNote("");
    try {
      setProviders(
        await api<Providers>("/providers/devin", {
          method: "POST",
          body: JSON.stringify({ key: devinKey }),
        }),
      );
      setDevinKey("");
      setNote("Devin key saved on this PC.");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function act(task: Task, path: string, body?: BodyInit) {
    setError("");
    try {
      await api(`/tasks/${task.id}/${path}`, { method: "POST", body });
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function approve(run: Run) {
    setError("");
    try {
      await api(`/runs/${run.id}/approve`, {
        method: "POST",
        body: JSON.stringify({ approved_by: "you" }),
      });
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="app">
      <header className="top">
        <span className="mark" aria-hidden="true" />
        <h1>Foreman</h1>
        <span className={`chip ${agent?.agent === "demo" ? "warn" : ""}`}>
          {agent ? (agent.label ?? agent.agent) : "…"}
        </span>
        <button className="link" onClick={() => setShowPhone((v) => !v)}>
          Phone
        </button>
        <button className="link" onClick={() => setShowSettings((v) => !v)}>
          Project
        </button>
      </header>

      {showSettings && (
        <div className="settings">
          <label>
            Repository folder
            <input
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder="C:\Software Projects\my-app"
            />
          </label>
          <label>
            Proof command
            <input value={check} onChange={(e) => setCheck(e.target.value)} placeholder="npm test" />
          </label>
          {providers && (
            <label>
              Agent
              <select
                value={providers.current}
                onChange={(e) => void chooseAgent(e.target.value)}
              >
                {providers.providers.map((row) => (
                  <option key={row.key} value={row.key}>
                    {row.label}
                    {row.ready ? "" : " — not ready"}
                  </option>
                ))}
              </select>
            </label>
          )}
          {providers && (
            <p className="hint-small">
              {providers.providers.find((row) => row.key === providers.current)?.note}
            </p>
          )}
          {providers?.current === "devin" && (
            <div className="row">
              <input
                type="password"
                value={devinKey}
                onChange={(e) => setDevinKey(e.target.value)}
                placeholder="Devin API key (apk_user_...)"
                aria-label="Devin API key"
              />
              <button className="ghost" onClick={() => void saveDevinKey()}>
                Save key
              </button>
            </div>
          )}
          <p className="hint-small">Foreman saves these on this PC.</p>
        </div>
      )}

      {showPhone && net && (
        <div className="settings">
          <div className="net-head">
            <strong>Phone and tablet access</strong>
            <button className="ghost" onClick={() => void togglePhone()}>
              {net.lan_enabled ? "Turn off" : "Turn on"}
            </button>
          </div>
          <p className="hint-small">
            {net.lan_enabled
              ? "On. Open the link below on a device on your Wi-Fi. The token is in the link. Foreman refuses every other device."
              : "Off. Foreman refuses every request that does not come from this PC."}
          </p>
          <input readOnly value={net.url} onFocus={(e) => e.currentTarget.select()} />
          {!net.this_pc && <p className="hint-small">You opened this from another device.</p>}
          {net.this_pc && (
            <div className="row">
              <button className="ghost" onClick={() => void copyLink()}>
                Copy link
              </button>
              <span className="hint-small">Token: {net.token.slice(0, 9)}…</span>
            </div>
          )}
        </div>
      )}

      <main className="talk">
        {entries.length === 0 && (
          <div className="hello">
            <p>Tell Foreman what to change.</p>
            <p className="hint-small">
              It copies the repo, runs your agent there, and proves the work with your check. It
              waits for your yes before the branch counts.
            </p>
          </div>
        )}

        {entries.map(({ task, run }) => (
          <div className="turn" key={task.id}>
            <div className="you">{task.intent || task.title}</div>
            <div className={`card ${run?.status ?? task.status}`}>
              <div className="card-head">
                <span className="dot" aria-hidden="true" />
                <span>{LINE[run?.status ?? task.status] ?? task.status}</span>
              </div>

              {run?.status === "running" && <pre className="live">{tail(run.log) || "…"}</pre>}

              {run?.status === "awaiting_approval" && (
                <>
                  <pre className="proof">{run.proof}</pre>
                  <div className="row">
                    <button className="primary" onClick={() => approve(run)}>
                      Approve
                    </button>
                    <button className="ghost" onClick={() => act(task, "undo")}>
                      Start over
                    </button>
                  </div>
                </>
              )}

              {run?.status === "needs_check" && (
                <pre className="proof">{run.proof}</pre>
              )}

              {run?.status === "failed" && (
                <>
                  <pre className="fail">{run.proof || "The agent exited with an error."}</pre>
                  <button className="ghost" onClick={() => act(task, "run")}>
                    Run again
                  </button>
                </>
              )}

              {run && (run.status === "done" || run.status === "approved") && (
                <p className="hint-small">Branch: {run.branch || "—"} · Approved by {run.approved_by || "you"}</p>
              )}

              {run && (
                <details className="activity">
                  <summary>Activity</summary>
                  <pre>{run.log || "No output yet."}</pre>
                </details>
              )}
            </div>
          </div>
        ))}
        <div ref={bottom} />
      </main>

      {error && <p className="banner">{error}</p>}
      {!error && note && <p className="note">{note}</p>}

      <footer className="composer">
        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
          rows={2}
          placeholder="Tell Foreman what to do…"
        />
        <div className="send-row">
          <button
            className={`mic ${recording ? "on" : ""}`}
            title="Hold to talk, or hold Alt"
            aria-label="Hold to talk"
            onPointerDown={() => void startVoice()}
            onPointerUp={() => stopVoice()}
            onPointerLeave={() => stopVoice()}
            onPointerCancel={() => stopVoice()}
          >
            <MicIcon />
            <span>{recording ? "Listening..." : "Hold to talk"}</span>
          </button>
          <button className="send" onClick={() => void send()} disabled={busy || !message.trim()}>
            Send
          </button>
        </div>
        <p className="hint-small">
          Proof: <code>{check || "none"}</code> · <code>{repo || "no folder set"}</code>
        </p>
      </footer>
    </div>
  );
}
