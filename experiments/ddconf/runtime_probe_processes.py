"""Independent probe copy of the reviewed local-descendant cleanup contract.

Copied from mesh_stream_campaign.py; frozen applications are not imported.
Remote ranks remain owned by the Donau launcher and scheduler.
"""
import os
from pathlib import Path
import signal
import subprocess
import time
from runtime_probe_common import require


def proc_identity(pid):
    try:
        text = Path('/proc') .joinpath(str(pid), 'stat').read_text()
        fields = text[text.rfind(')') + 2:].split()
        return {'pid': pid, 'ppid': int(fields[1]), 'session': int(fields[3]),
                'start_ticks': int(fields[19]), 'state': fields[0]}
    except (OSError, ValueError, IndexError):
        return None

class OwnedProcesses:
    """Follow owned local descendants across start_new_session boundaries.

    PID reuse is checked by /proc start ticks before every signal. A remote MPI
    rank is not a local descendant; drun/scheduler termination remains its owner.
    """
    def __init__(self, pid):
        self.root = pid
        self.known = {}
        self.errors = []
        first = proc_identity(pid)
        if first:
            self.known[pid] = dict(first, depth=0)
        else:
            self.errors.append('Owned root process identity was not observable')

    def snapshot(self):
        pending = list(self.known)
        visited = set()
        while pending:
            pid = pending.pop()
            if pid in visited:
                continue
            visited.add(pid)
            observed = proc_identity(pid)
            previous = self.known.get(pid)
            if not observed or not previous or observed['start_ticks'] != previous['start_ticks']:
                continue
            self.known[pid] = dict(observed, depth=previous['depth'])
            try:
                tasks = list((Path('/proc') / str(pid) / 'task').iterdir())
                require(len(tasks) <= 4096, 'Owned process has too many threads for bounded cleanup tracking')
                children = set()
                for task in tasks:
                    try:
                        children.update(int(x) for x in (task / 'children').read_text().split())
                    except (FileNotFoundError, ProcessLookupError):
                        pass  # The thread exited between procfs observations.
                for child in children:
                    identity = proc_identity(child)
                    if identity:
                        self.known[child] = dict(identity, depth=previous['depth'] + 1)
                        pending.append(child)
            except (FileNotFoundError, ProcessLookupError):
                pass
            except PermissionError as exc:
                self.errors.append(str(exc))

    def running(self):
        result = []
        for pid, previous in self.known.items():
            current = proc_identity(pid)
            if current and current['start_ticks'] == previous['start_ticks'] and current['state'] != 'Z':
                result.append(dict(current, depth=previous['depth']))
        return result

    def stop(self, process):
        try:
            self.snapshot()
        except Exception as exc:
            self.errors.append(type(exc).__name__ + ': ' + str(exc))
        before = self.running()
        signals = []
        for number, seconds in [(signal.SIGTERM, 5), (signal.SIGKILL, 5)]:
            for observed in sorted(self.running(), key=lambda row: row['depth'], reverse=True):
                current = proc_identity(observed['pid'])
                if current and current['start_ticks'] == observed['start_ticks'] and current['state'] != 'Z':
                    try:
                        os.kill(observed['pid'], number)
                        signals.append({'pid': observed['pid'], 'start_ticks': observed['start_ticks'], 'signal': int(number)})
                    except ProcessLookupError:
                        pass
            deadline = time.monotonic() + seconds
            while self.running() and time.monotonic() < deadline:
                process.poll()  # Reap the owned wrapper promptly.
                try:
                    self.snapshot()
                except Exception as exc:
                    self.errors.append(type(exc).__name__ + ': ' + str(exc))
                time.sleep(0.1)
            if not self.running():
                break
        if process.poll() is None and self.root not in self.known:
            # Popen retains ownership of its direct child even when procfs is
            # unavailable. Descendant cleanup remains explicitly unverified.
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        process.wait(timeout=5)
        remaining = self.running()
        return {'scope': 'Observed owned local descendants, matched by PID and start ticks; remote ranks are delegated to the owned launcher/scheduler',
                'before': before, 'signals': signals, 'remaining_running': remaining,
                'known': list(self.known.values()), 'tracking_errors': self.errors,
                'passed': not remaining and not self.errors, 'remote_process_exit_independently_verified': False}
