"""Structured Codex app-server authentication over stdio, without log scraping."""

import json
import os
from queue import Empty, Queue
import subprocess
import threading
import time


class LoginStopped(Exception):
    pass


class CodexRPC:
    def __init__(self, home, active):
        self.home, self.active = home, active
        self.messages, self.events = Queue(), []
        self.sequence = 0

    def __enter__(self):
        env = {"HOME": str(self.home), "CODEX_HOME": str(self.home),
               "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}
        self.process = subprocess.Popen(["codex", "app-server"], cwd=self.home, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

        def collect():
            try:
                for line in self.process.stdout:
                    try:
                        self.messages.put(json.loads(line))
                    except ValueError:
                        continue
            finally:
                self.messages.put(None)

        self.reader = threading.Thread(target=collect, daemon=True)
        self.reader.start()
        try:
            self.request("initialize", {"clientInfo": {"name": "factory_codex_login", "version": "1.0.0"}})
            self.send({"method": "initialized"})
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def receive(self, deadline):
        while time.monotonic() < deadline:
            if not self.active():
                raise LoginStopped()
            try:
                message = self.messages.get(timeout=min(2, max(0, deadline - time.monotonic())))
            except Empty:
                continue
            if message is None:
                raise RuntimeError("Codex authentication process exited")
            if isinstance(message, dict):
                return message
        raise TimeoutError("Codex authentication timed out")

    def request(self, method, params):
        self.sequence += 1
        request_id = self.sequence
        self.send({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + 30
        while True:
            message = self.receive(deadline)
            if message.get("id") == request_id:
                if "error" in message:
                    raise RuntimeError("Codex authentication request failed")
                return message["result"]
            self.events.append(message)

    def wait_login(self, login_id):
        deadline = time.monotonic() + 15 * 60
        while True:
            message = self.events.pop(0) if self.events else self.receive(deadline)
            if message.get("method") == "account/login/completed":
                data = message.get("params", {})
                if data.get("loginId") == login_id:
                    if not data.get("success"):
                        raise RuntimeError("Codex sign-in was not completed")
                    return

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()
