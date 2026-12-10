# Foreman

A task board where an agent must make a named check pass, and you say yes before the branch counts.

Foreman answers one question: **did the agent finish the task, or say it finished?**
A task is only **Done** when its proof command exits 0 and a person approves the branch.

## What it does

1. You make a task: a repo folder, one instruction, and a proof command (`npm test`, `pytest -q`, `curl -f localhost:8000/health`).
2. Foreman makes a branch and a separate git worktree, then runs your agent in that worktree. Your checkout is never touched.
3. Foreman runs the proof command itself, in the worktree.
4. If the check fails, the task fails. The agent's opinion does not count.
5. If the check passes, the task waits for you. Approve it, or undo everything in one click.

## Quick start (Windows)

```powershell
cd "C:\Software Projects\foreman"

# Backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt

# Frontend
cd frontend
npm install
npm run build
cd ..

# Run
.\.venv\Scripts\python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

For UI development: `cd frontend; npm run dev` (port 5173, proxies to 8000).

## The agent

Foreman runs one coding agent in its own worktree. Pick it in the **Project** panel:

| Choice | What runs | Where it works |
| --- | --- | --- |
| Claude Code | `claude -p` (prompt on stdin) | this PC, in the worktree |
| Cursor | Cursor's `agent -p` | this PC, in the worktree |
| Devin | Devin's cloud API | Devin's cloud, on its copy of the repo |
| Your command | `FOREMAN_AGENT_CMD` | this PC, in the worktree |
| Demo agent | a small built-in script | this PC, in the worktree |

Foreman looks for Claude and Cursor by itself and says which one is ready. Claude is the
default when it is installed, else the demo agent.

- **Claude Code:** `npm install -g @anthropic-ai/claude-code`, then run `claude` once to sign in.
- **Cursor:** `irm 'https://cursor.com/install?win32=true' | iex` in PowerShell, then `agent login` once.
- **Devin:** paste your API key in the Project panel. The key stays on this PC, in
  `backend/data/config.json`, and is only sent to Devin over HTTPS.

Your own command:

```powershell
$env:FOREMAN_AGENT_CMD = 'my-agent "{prompt}"'
```

If no agent is installed, the demo agent runs. It writes `.foreman-demo.txt`, so you can
test the whole flow first. The header shows the agent in use.

### Devin cannot be checked here

Devin works on a copy of the repo inside Devin, not in your worktree. So the proof command
cannot run. A Devin run ends as **needs check** with the pull request link. You read the
change yourself. This is the one case where Foreman cannot prove the work.

## Tests

```powershell
cd backend
..\.venv\Scripts\python -m pytest -q
```

The tests make a real git repo, run the demo agent in a real worktree, and check the approval and undo path.

## Start it as one app

```powershell
cd "C:\Software Projects\foreman"
.\.venv\Scripts\python foreman.py
```

`foreman.py` starts the server and opens the board in its own window, not in a browser tab.
Close that window or press Ctrl+C to stop.

## Phone and tablet access

Your PC keeps the work and the data. A phone or tablet on the same Wi-Fi only sees the board.

1. Open Foreman on the PC and press **Phone**.
2. Press **Turn on**, then **Copy link**.
3. Open that link on the phone. The link carries a token. Drop the token and the phone is refused.

The PC refuses every other device in these cases:

- Phone access is off. This is the default.
- The request has no token, or the wrong one.
- The device is not on your network.

The port is open on your network from the moment Foreman starts. Nothing is answered without the token, and Windows asks once to allow the port on private networks.
Do not open the port on the internet.

## Voice input

Hold the mic button, or hold **Alt**, and speak. Let go. Your words go into the message box.

A small whisper model writes the words down on your PC. The recording goes to one file in
`backend/data/tmp`, the model reads it, and the file is deleted at once. No audio goes to
the internet.

The model is `base.en` and about 150 MB. Foreman downloads it once, into
`backend/data/models`, the first time you use voice. After that it runs offline.

- `FOREMAN_STT_MODEL` picks another model: `tiny.en` (faster, rougher) or `small.en` (slower, better).
- `FOREMAN_STT_LANG` is `en` by default. Set it to `auto` to let the model guess.
- Edge asks for the microphone once. Allow it, or voice does nothing.

## Limits, stated plainly

- **No accounts.** One token for the paired devices, no user names, no passwords. Do not open it to the internet.
- **No push and no merge.** Approval marks the branch as yours. You merge it. That is on purpose.
- **No stop button.** A run in progress cannot be killed from the UI yet. The worktree is separate, so stop the process and undo.
- **One run per task at a time.** No planner, no several agents at once.
- **The check runs your project code.** A worktree is not a sandbox.

## What it adds to Barnaby

Foreman is a newer app of the same family. The parts that are new here:

- **A proof gate.** Barnaby checks the agent's work too, but Foreman refuses to call a task
  done until your own command exits 0 and you approve the branch.
- **One message, one task.** Type or speak, and Foreman makes the branch, the worktree, the
  run and the proof in one step.
- **Voice on this PC.** Speech is turned into text by a local whisper model. No audio leaves
  the machine.
- **A phone door.** The board answers on your Wi-Fi, and only with the token.

Foreman does not change or share code with Barnaby. Barnaby stays as it is.

## This is its own app

Foreman is separate software. It does not change, call, copy or share code with `Barnaby Interface` or any other app in this folder.
Barnaby stays exactly as it is. Foreman is the one that also answers over the network.

## Next step

Phone approval: when a run waits for a yes, Foreman calls you, reads the change in one sentence, and you press 1 or 2.
That is the one thing a desktop app cannot do, and it comes straight from the Jarvis video.
