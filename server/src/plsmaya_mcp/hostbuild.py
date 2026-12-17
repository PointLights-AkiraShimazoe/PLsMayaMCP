# -*- coding: utf-8 -*-
u"""ホストでビルドを回す口（0.3.8）。

Maya の外（Windows の上）で、設定ファイルに書いたビルドのスクリプトだけを回す。
- 設定ファイル（人が中を見て決める）: 環境変数 PLSMCP_HOST_BUILDS、
  無ければ利用者ごとの置き場（Windows: %LOCALAPPDATA%\\PLsTools\\PLsMayaMCP\\host_builds.json）、
  それも無ければ <REPO>\\host_builds.json。
  0.3.11: 版ごとのフォルダへ入れ直しても一覧が消えないよう、利用者ごとの置き場を足した
- 回し方: powershell -NoProfile -ExecutionPolicy Bypass -File "<スクリプト>" <許した引数>
  作業フォルダはスクリプトのフォルダ。窓を出さず、標準入力は空。
- 1 回の呼び出しで待たない。見張り役（このモジュールを python -m で起動）が子のプロセスを回し、
  出力を全部ログに書き、終わったら終了コードを job ファイルに書く。MCP サーバが立ち上げ直されても続く。
- ログと job: 環境変数 PLSMCP_HOST_BUILD_LOGS、無ければ <REPO>\\_host_build_logs（job は jobs\\ の下）

好きなコマンドを渡せる口にはしない。名前は設定ファイルにある物だけ、引数も設定で許した物だけ。
"""
import json
import os
import subprocess
import sys
import time
import uuid

from . import config

ACTIVE = ("starting", "running")
SUMMARY_PREFIXES = ("RESULT:", "INSTALL-", "RT-SHADER:")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
BREAKAWAY = 0x01000000      # CREATE_BREAKAWAY_FROM_JOB


def user_config_path():
    u"""利用者ごとの設定ファイルの場所（版を入れ直しても変わらない）。"""
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    if base:
        return os.path.join(base, "PLsTools", "PLsMayaMCP", "host_builds.json")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(xdg, "plsmaya-mcp", "host_builds.json")


def config_candidates():
    u"""設定ファイルを探す順（環境変数 → 利用者ごと → <REPO>）。"""
    out = []
    env = os.environ.get("PLSMCP_HOST_BUILDS")
    if env:
        out.append(("env", env))
    out.append(("user", user_config_path()))
    out.append(("repo", os.path.join(config.REPO_ROOT, "host_builds.json")))
    return out


def config_path():
    u"""読む設定ファイル。環境変数があればそれ（無くても他は探さない）、無ければ最初に見つかった物。
    どれも無ければ利用者ごとの場所を返す（そこに作れば読まれる）。"""
    cands = config_candidates()
    if cands[0][0] == "env":
        return cands[0][1]
    for _, p in cands:
        if os.path.isfile(p):
            return p
    return user_config_path()


def log_dir():
    return os.environ.get("PLSMCP_HOST_BUILD_LOGS") or os.path.join(config.REPO_ROOT, "_host_build_logs")


def jobs_dir():
    return os.path.join(log_dir(), "jobs")


# ------------------------------------------------------------------ 設定
def load_builds():
    u"""設定ファイルを読む。{名前: 定義}, 設定ファイルのパス を返す。無ければ空。"""
    p = config_path()
    if not os.path.isfile(p):
        return {}, p
    with open(p, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    builds = {}
    for b in data.get("builds") or []:
        name = str(b.get("name") or "").strip()
        script = str(b.get("script") or "").strip()
        if not name or not script:
            continue
        builds[name] = {
            "name": name,
            "script": os.path.abspath(script),
            "description": b.get("description") or "",
            "args": b.get("args") or {},
            "timeout_minutes": float(b.get("timeout_minutes") or 30),
            # false: Maya を閉じなくてよい作業（画像づくりなど）。Maya の確認をせず、専用 Maya も閉じない
            "maya_closed": b.get("maya_closed", True) is not False,
        }
    return builds, p


def build_argv(build, args):
    u"""許した引数だけを PowerShell の引数の並びにする。許していない物は断る（ValueError）。
    種類: switch（true の時だけ名前を付ける）／choice（choices の 1 つ。並びは渡せない）"""
    spec = build.get("args") or {}
    argv = []
    for key, value in (args or {}).items():
        if key not in spec:
            raise ValueError(u"許していない引数です: {}（許している引数: {}）".format(
                key, ", ".join(sorted(spec)) or u"なし"))
        s = spec[key] if isinstance(spec[key], dict) else {}
        kind = s.get("type", "switch")
        if kind == "switch":
            if value is True:
                argv.append(key)
            elif value not in (False, None):
                raise ValueError(u"{} は true / false で渡してください".format(key))
        elif kind == "choice":
            choices = [str(c) for c in s.get("choices") or []]
            v = str(value)
            if isinstance(value, (list, tuple)) or v not in choices:
                raise ValueError(u"{} に渡せるのは次の 1 つだけです: {}".format(key, ", ".join(choices)))
            argv += [key, v]
        else:
            raise ValueError(u"設定ファイルの引数の種類が分かりません: {} ({})".format(key, kind))
    return argv


def command_line(build, argv):
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", build["script"]] + list(argv)


# ------------------------------------------------------------------ job
def _job_path(job_id):
    if not job_id or any(c in job_id for c in "\\/:.") or len(job_id) > 64:
        raise ValueError(u"job の名前が正しくありません: {}".format(job_id))
    return os.path.join(jobs_dir(), job_id + ".json")


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _alive(pid):
    from . import server       # 生死の確かめ方は server と同じ（Windows は OpenProcess）
    return server._pid_alive(pid)


def read_job(job_id):
    job = _read(_job_path(job_id))
    if job is None:
        raise ValueError(u"job がありません: {}".format(job_id))
    if job.get("state") in ACTIVE and not _alive(job.get("supervisor_pid")):
        job["state"] = "lost"      # 見張り役が居ない（PC の再起動など）。ログは残っている
    return job


def running_job(name):
    d = jobs_dir()
    try:
        names = sorted(os.listdir(d), reverse=True)
    except OSError:
        return None
    for n in names:
        if not n.endswith(".json"):
            continue
        job = _read(os.path.join(d, n))
        if job and job.get("name") == name and job.get("state") in ACTIVE and _alive(job.get("supervisor_pid")):
            return job
    return None


def _spawn_supervisor(path, cwd):
    u"""見張り役を起動する。MCP サーバ（Claude Desktop）が閉じても続くよう、できればジョブの外へ出す。"""
    argv = [sys.executable, "-m", "plsmaya_mcp.hostbuild", path]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cwd, close_fds=True)
    if os.name != "nt":
        return subprocess.Popen(argv, start_new_session=True, **kw)
    try:
        return subprocess.Popen(argv, creationflags=NO_WINDOW | NEW_GROUP | BREAKAWAY, **kw)
    except OSError:          # 親のジョブが外へ出るのを許していない
        return subprocess.Popen(argv, creationflags=NO_WINDOW | NEW_GROUP, **kw)


def start_job(build, argv, who):
    u"""見張り役を起動して、すぐ job を返す。同じ名前が走っていれば、その job を返す（二重に走らせない）。"""
    cur = running_job(build["name"])
    if cur:
        cur = dict(cur)
        cur["already_running"] = True
        return cur
    os.makedirs(jobs_dir(), exist_ok=True)
    job_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    job = {"job": job_id, "name": build["name"], "script": build["script"], "args": list(argv),
           "cmd": command_line(build, argv), "cwd": os.path.dirname(build["script"]),
           "log": os.path.join(log_dir(), "{}_{}.log".format(build["name"], job_id)),
           "who": who, "started": time.time(), "state": "starting",
           "timeout_minutes": build.get("timeout_minutes", 30)}
    path = _job_path(job_id)
    _write(path, job)
    sup = _spawn_supervisor(path, job["cwd"])
    job["supervisor_pid"] = sup.pid
    cur = _read(path) or job                 # 見張り役が先に書いていることがある
    cur["supervisor_pid"] = sup.pid
    _write(path, cur)
    return cur


def stop_job(job_id, who):
    job = read_job(job_id)
    if job.get("state") not in ACTIVE:
        return job
    with open(_job_path(job_id) + ".stop", "w", encoding="utf-8") as f:
        f.write(u"{}\t{}".format(time.strftime("%Y-%m-%d %H:%M:%S"), who))
    end = time.time() + 15
    while time.time() < end:
        job = read_job(job_id)
        if job.get("state") not in ACTIVE:
            return job
        time.sleep(0.5)
    return read_job(job_id)


def _decode(raw):
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def tail(path, lines=40, max_bytes=262144):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            raw = f.read()
    except OSError:
        return [], []
    text = _decode(raw).replace("\r\n", "\n").replace("\r", "\n")
    all_lines = [l for l in text.split("\n")]
    while all_lines and not all_lines[-1].strip():
        all_lines.pop()
    summary = [l.strip() for l in all_lines if l.strip().startswith(SUMMARY_PREFIXES)]
    return all_lines[-int(lines):] if lines else [], summary


def status(job_id, lines=40):
    job = read_job(job_id)
    out, summary = tail(job.get("log"), lines)
    res = {k: job.get(k) for k in ("job", "name", "state", "exit_code", "log", "who", "args", "started", "finished",
                                   "stopped_by")}
    res["seconds"] = round((job.get("finished") or time.time()) - (job.get("started") or time.time()), 1)
    res["summary"] = summary
    res["tail"] = out
    return res


# ------------------------------------------------------------------ 見張り役（python -m plsmaya_mcp.hostbuild <job.json>）
def _kill_tree(pid):
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=60,
                       creationflags=NO_WINDOW)
    else:
        import signal
        try:
            os.killpg(os.getpgid(int(pid)), signal.SIGKILL)
        except OSError:
            try:
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass


def supervise(path):
    job = _read(path)
    if not job:
        return 2
    stop_file = path + ".stop"
    os.makedirs(os.path.dirname(job["log"]), exist_ok=True)
    with open(job["log"], "ab") as log:
        head = [u"# PLsMayaMCP host build",
                u"# name: {}  job: {}".format(job["name"], job["job"]),
                u"# who: {}".format(job.get("who")),
                u"# started: {}".format(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(job["started"]))),
                u"# command: {}".format(subprocess.list2cmdline(job["cmd"])),
                u"# cwd: {}".format(job["cwd"]), u""]
        log.write((u"\r\n".join(head) + u"\r\n").encode("utf-8"))
        log.flush()
        try:
            p = subprocess.Popen(job["cmd"], cwd=job["cwd"], stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                 start_new_session=(os.name != "nt"))
        except OSError as e:
            log.write(u"# 起動に失敗: {}\r\n".format(e).encode("utf-8"))
            job.update(state="failed", exit_code=None, finished=time.time(), error=str(e))
            _write(path, job)
            return 1
        cur = _read(path) or job
        cur.update(state="running", pid=p.pid)
        _write(path, cur)
        deadline = job["started"] + float(job.get("timeout_minutes") or 30) * 60.0
        state = None
        stopped_by = None
        while p.poll() is None:
            if os.path.isfile(stop_file):
                stopped_by = open(stop_file, encoding="utf-8").read().strip()
                state = "stopped"
            elif time.time() > deadline:
                state = "timeout"
            if state:
                _kill_tree(p.pid)
                try:
                    p.wait(30)
                except subprocess.TimeoutExpired:
                    pass
                break
            time.sleep(1.0)
        code = p.poll()
        if state is None:
            state = "done" if code == 0 else "failed"
        note = {"stopped": u"止めました（{}）".format(stopped_by), "timeout": u"時間切れで止めました（{} 分）".format(
            job.get("timeout_minutes"))}.get(state, u"")
        log.write(u"\r\n# {} exit code: {} {}\r\n".format(state, code, note).encode("utf-8"))
    cur = _read(path) or job
    cur.update(state=state, exit_code=code, finished=time.time())
    if stopped_by:
        cur["stopped_by"] = stopped_by
    _write(path, cur)
    try:
        os.remove(stop_file)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(supervise(sys.argv[1]))
