import json
import threading
import time

import requests
from PyQt6.QtCore import QThread, pyqtSignal

from . import config, prompt, tools


class HealthWorker(QThread):
    """Polls /health until llama-server has finished loading the model."""
    ready = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, timeout: int = 240):
        super().__init__()
        self.timeout = timeout
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        t0 = time.time()
        while not self._stop and time.time() - t0 < self.timeout:
            try:
                if requests.get(f"{config.BASE_URL}/health", timeout=2).status_code == 200:
                    self.ready.emit()
                    return
            except requests.RequestException:
                pass
            self.msleep(500)
        if not self._stop:
            self.failed.emit("Timed out waiting for the model to load.")


class ChatWorker(QThread):
    """Plain chat, or (when `agent` is given) an automation loop with tool calls."""
    status = pyqtSignal(str)
    token = pyqtSignal(str)
    sources = pyqtSignal(list)
    stats = pyqtSignal(str)
    step_done = pyqtSignal(str)                       # markdown of one finished agent step
    approval_needed = pyqtSignal(str, str, str, str)  # tool, description, risk, details
    finished_ok = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, history, user_text, temperature, use_web, files,
                 max_tokens=1024, system_text="", agent=None):
        super().__init__()
        self.history, self.user_text = history, user_text
        self.temperature, self.use_web, self.files = temperature, use_web, files
        self.max_tokens = max_tokens
        self.system_text = system_text
        self.agent = agent
        self._abort = False
        self._event = threading.Event()
        self._decision = "no"
        self._allow_files = False

    # ---- control from the UI thread ----
    def abort(self):
        self._abort = True
        self._event.set()

    def resolve_approval(self, decision: str):
        self._decision = decision
        self._event.set()

    # ---- thread body ----
    def run(self):
        try:
            if self.agent:
                self._run_agent()
            else:
                self._run_chat()
        except requests.ConnectionError:
            self.failed.emit("Cannot reach llama-server. Is a model loaded?")
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else "?"
            hint = " (the context window is probably full: raise ctx and reload the model)" if code == 400 else ""
            self.failed.emit(f"llama-server returned HTTP {code}{hint}")
        except Exception as e:
            self.failed.emit(str(e))

    def _stream(self, messages):
        payload = {"messages": messages, "temperature": self.temperature,
                   "max_tokens": self.max_tokens, "stream": True}
        out, n, t_first = [], 0, None
        with requests.post(f"{config.BASE_URL}/v1/chat/completions",
                           json=payload, stream=True, timeout=(5, 600)) as r:
            r.raise_for_status()
            r.encoding = "utf-8"
            for line in r.iter_lines(chunk_size=1, decode_unicode=True):  # chunk_size=1: no read-ahead
                if self._abort:
                    break
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                choices = json.loads(data).get("choices") or [{}]
                delta = choices[0].get("delta", {}).get("content")
                if delta:
                    if t_first is None:
                        t_first = time.time()
                    n += 1
                    out.append(delta)
                    self.token.emit(delta)
        dt = (time.time() - t_first) if t_first else 0.0
        return "".join(out), n, dt

    def _emit_stats(self, n, dt):
        if n > 1 and dt > 0:
            self.stats.emit(f"~{n / dt:.1f} tok/s")

    # ---- plain chat ----
    def _run_chat(self):
        messages, srcs = prompt.build_messages(
            self.history, self.user_text, self.use_web, self.files,
            self.status.emit, self.system_text)
        if srcs:
            self.sources.emit(srcs)
        if self._abort:
            self.finished_ok.emit("")
            return
        self.status.emit("Generating…")
        text, n, dt = self._stream(messages)
        self._emit_stats(n, dt)
        self.finished_ok.emit(text)

    # ---- automation loop ----
    def _fit(self, messages, n_hist):
        """Keep the prompt inside the context window by trimming old tool output, then old history."""
        ctx = int(self.agent.get("ctx", 4096))
        budget = int(max(1500, (ctx - self.max_tokens)) * 2.6)  # rough characters
        while sum(len(m["content"]) for m in messages) > budget:
            for i in range(1, len(messages) - 2):
                c = messages[i]["content"]
                if c.startswith("[TOOL RESULT") and len(c) > 300:
                    messages[i]["content"] = c.split("\n", 1)[0] + "\n…[older output trimmed to save space]"
                    break
            else:
                if n_hist[0] >= 2 and len(messages) > 4:
                    del messages[1:3]
                    n_hist[0] -= 2
                else:
                    return

    def _ask(self, tool, desc, risk, details):
        if self._abort:
            return "no"
        self._event.clear()
        self._decision = "no"
        self.status.emit("Waiting for your approval…")
        self.approval_needed.emit(tool, desc, risk, details)
        self._event.wait()
        return "no" if self._abort else self._decision

    def _do_tool(self, tool, args):
        cfg = self.agent
        short = tools.short_desc(tool, args if isinstance(args, dict) else {})
        try:
            norm, desc, risk, details = tools.prepare(tool, args, cfg)
        except tools.ToolError as e:
            tools.audit(f"BLOCKED {tool} {short}: {e}")
            return False, f"BLOCKED: {e}", f"> ⛔ `{tool}` {short} — blocked: {e}"

        if tools.needs_approval(risk, cfg) and not (self._allow_files and risk != "exec"):
            decision = self._ask(tool, desc, risk, details)
            if decision == "no":
                tools.audit(f"DENIED {tool} {short}")
                return (False, "The user DENIED this action. Do not retry it. Explain or choose another approach.",
                        f"> 🚫 `{tool}` {short} — denied by you")
            if decision == "all" and risk != "exec":
                self._allow_files = True

        self.status.emit(f"Running {tool}…")
        ok, out = tools.run(tool, norm, cfg, lambda: self._abort)
        tools.audit(f"{'OK' if ok else 'FAIL'} {tool} {short}")
        return ok, tools.clip(out), f"> 🔧 `{tool}` {short} — {'✅' if ok else '❌'}"

    def _run_agent(self):
        cfg = self.agent
        max_steps = int(cfg.get("max_steps", 12))
        persona = (self.system_text or "").strip() or prompt.DEFAULT_PERSONA
        messages, srcs = prompt.build_messages(
            self.history, self.user_text, self.use_web, self.files, self.status.emit,
            persona + "\n\n" + tools.agent_prompt(cfg))
        if srcs:
            self.sources.emit(srcs)
        n_hist = [min(len(self.history), prompt.HISTORY_TURNS)]
        committed, total_n, total_dt = [], 0, 0.0
        try:
            for step in range(1, max_steps + 1):
                if self._abort:
                    break
                self.status.emit(f"Thinking… (step {step}/{max_steps})")
                self._fit(messages, n_hist)
                text, n, dt = self._stream(messages)
                total_n, total_dt = total_n + n, total_dt + dt
                if self._abort:
                    if text.strip():
                        committed.append(text.strip() + "\n\n_(stopped)_")
                    break

                call = tools.parse_tool_call(text)
                if call is None:                      # no tool call -> final answer
                    committed.append(text.strip() or "_(no response)_")
                    break

                pre = text[:call["start"]].strip()
                messages.append({"role": "assistant", "content": text[:call["end"]]})
                if "error" in call:
                    line = f"> ⚠️ invalid tool call — retrying"
                    result = f"[TOOL RESULT: error]\n{call['error']}\n[END TOOL RESULT]"
                else:
                    ok, out, line = self._do_tool(call["tool"], call["args"])
                    result = (f"[TOOL RESULT: {call['tool']} | {'ok' if ok else 'error'}]\n{out}\n[END TOOL RESULT]\n"
                              "Continue the task. If it is finished, reply with a brief summary and no tool block.")
                md = (pre + "\n\n" if pre else "") + line
                committed.append(md)
                self.step_done.emit(md)
                messages.append({"role": "user", "content": result})
            else:
                committed.append(f"_Stopped after {max_steps} steps. Say “continue” to keep going._")
        except Exception as e:
            if not committed:
                raise
            committed.append(f"⚠️ Stopped: {e}")
        self._emit_stats(total_n, total_dt)
        self.finished_ok.emit("\n\n".join(committed))
