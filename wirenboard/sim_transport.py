"""Nonblocking IPC for the offline WB7 simulator; not a hardware transport."""
import os
from pathlib import Path
import re
import subprocess

MARKER = "SIMULATION,backend=wb7-native,rf=disabled"
COMMAND = re.compile(r"(?:HELLO|STATUS|PING|STOP|ARM [A-Z]{2} [0-9a-f]{2} [0-9a-f]{8}|(?:FIRE|KEEP) [0-9a-f]{8})")


class SimTransport:
    def __init__(self, executable):
        path = Path(executable).resolve(strict=True)
        self.process = subprocess.Popen([str(path), "--simulate"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        bufsize=0, close_fds=True)
        self.buffer = bytearray()
        self.marked = False
        try:
            os.set_blocking(self.process.stdin.fileno(), False)
            os.set_blocking(self.process.stdout.fileno(), False)
        except Exception:
            self.close()
            raise

    def write(self, command):
        if self.process.poll() is not None:
            raise OSError("WB7 simulator exited")
        if not isinstance(command, str) or not COMMAND.fullmatch(command):
            raise ValueError("Invalid simulator command")
        if not self.marked and command != "HELLO":
            raise OSError("WB7 simulation marker not received")
        data = (command + "\n").encode("ascii")
        if os.write(self.process.stdin.fileno(), data) != len(data):
            raise OSError("Incomplete simulator IPC write")

    def read_lines(self):
        try:
            data = os.read(self.process.stdout.fileno(), 4096)
        except BlockingIOError:
            if self.process.poll() is not None:
                raise OSError("WB7 simulator exited")
            return []
        if not data:
            raise OSError("WB7 simulator disconnected")
        self.buffer.extend(data)
        if len(self.buffer) > 16384:
            raise OSError("WB7 simulator output too long")
        lines = []
        while b"\n" in self.buffer:
            raw, _, rest = self.buffer.partition(b"\n")
            self.buffer[:] = rest
            line = raw.decode("ascii")
            if not self.marked:
                if line != MARKER:
                    raise OSError("Expected offline WB7 simulation marker")
                self.marked = True
            elif line == MARKER or len(line) > 512:
                raise OSError("Invalid simulator response")
            else:
                lines.append(line)
        if len(lines) > 128:
            raise OSError("Too many simulator responses")
        return lines

    def close(self):
        # EOF tells the child to disarm; bounded waits, then terminate/kill.
        if self.process.stdin and not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=0.15)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=0.15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=0.2)
        finally:
            if self.process.stdout and not self.process.stdout.closed:
                self.process.stdout.close()
