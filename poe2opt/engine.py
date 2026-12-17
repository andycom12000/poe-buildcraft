"""PoB2 engine workers: long-lived luajit processes that each hold one build and evaluate candidate trees.

Where the engine is comes from environment variables, else from poe2opt/local.json (not in git: it holds paths of
this machine):
  POE2OPT_ENGINE   the engine checkout's src folder (a PathOfBuilding-PoE2 git checkout)
  POE2OPT_LUAJIT   luajit.exe
  POE2OPT_WORK     folder for logs and generated build files (default: work/ next to this file)
  POE2OPT_FIXTURES folder of the test builds the engine tests use (poe2opt/tests)

A worker runs lua/opt_worker.lua with the engine's src as working directory, like PoB's own headless wrapper.
"""
import json
import os
import queue
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER_LUA = os.path.join(HERE, 'lua', 'opt_worker.lua')

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass


def load_config():
    """{engine, luajit, work, fixtures}: environment variables first, then local.json."""
    path = os.path.join(HERE, 'local.json')
    cfg = json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else {}
    engine = os.environ.get('POE2OPT_ENGINE') or cfg.get('engine')
    luajit = os.environ.get('POE2OPT_LUAJIT') or cfg.get('luajit')
    work = os.environ.get('POE2OPT_WORK') or cfg.get('work') or os.path.join(HERE, 'work')
    fixtures = os.environ.get('POE2OPT_FIXTURES') or cfg.get('fixtures')
    if not engine or not luajit:
        raise SystemExit('poe2opt needs the engine: set POE2OPT_ENGINE (src folder of a PoB2 checkout) and '
                         'POE2OPT_LUAJIT, or write them as "engine" and "luajit" in %s' % path)
    return {'engine': engine, 'luajit': luajit, 'work': work, 'fixtures': fixtures}


class EngineError(RuntimeError):
    pass


class Worker:
    """One luajit process. call() sends a command and returns its answer (a dict); errors raise EngineError."""

    def __init__(self, cfg=None, overlay=None, log_name=None):
        cfg = cfg or load_config()
        os.makedirs(cfg['work'], exist_ok=True)
        env = dict(os.environ)
        env['POE2OPT_OVERLAY'] = overlay or ''
        log_path = os.path.join(cfg['work'], log_name or 'worker_%d.log' % threading.get_ident())
        self.log = open(log_path, 'wb')
        self.proc = subprocess.Popen([cfg['luajit'], WORKER_LUA], cwd=cfg['engine'], env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.log)
        self._read()            # the ready line
        self.summary = None

    def _read(self):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise EngineError('worker exited (log: %s)' % self.log.name)
            if line.startswith(b'@@J '):
                ans = json.loads(line[4:].decode('utf-8'))
                if 'error' in ans:
                    raise EngineError(ans['error'])
                return ans

    def call(self, cmd, **kw):
        kw['cmd'] = cmd
        self.proc.stdin.write(json.dumps(kw).encode('utf-8') + b'\n')
        self.proc.stdin.flush()
        return self._read()

    def load(self, path):
        self.summary = self.call('load', path=os.path.abspath(path).replace('\\', '/'))
        return self.summary

    def close(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write(b'{"cmd":"quit"}\n')
                self.proc.stdin.flush()
                self.proc.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
        for f in (self.proc.stdin, self.proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        self.log.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Pool:
    """N workers holding the same build. map() evaluates commands in parallel and keeps their order."""

    def __init__(self, path, n, cfg=None, overlay=None):
        cfg = cfg or load_config()
        with ThreadPoolExecutor(n) as ex:
            self.workers = list(ex.map(lambda i: Worker(cfg, overlay, 'pool_%d.log' % i), range(n)))
            list(ex.map(lambda w: w.load(path), self.workers))
        self.free = queue.Queue()
        for w in self.workers:
            self.free.put(w)
        self.ex = ThreadPoolExecutor(n)

    @property
    def summary(self):
        return self.workers[0].summary

    def _one(self, item):
        cmd, kw = item
        w = self.free.get()
        try:
            return w.call(cmd, **kw)
        finally:
            self.free.put(w)

    def map(self, items):
        """items: [(cmd, kwargs), ...] -> answers in the same order."""
        return list(self.ex.map(self._one, items))

    def close(self):
        self.ex.shutdown()
        for w in self.workers:
            w.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
