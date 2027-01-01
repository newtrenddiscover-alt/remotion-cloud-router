"""Runs inside the GPU pod. Installs a Remotion project, draws it in parallel chunks on the GPU and joins the chunks without re-encoding.

Three ways in:
  router.py (your computer)  uploads the project over HTTPS, reads /status, downloads /file, then deletes the pod
  Runpod template            set PROJECT_URL to a git URL; the pod draws it and serves the MP4
  Runpod Hub                 handler.py imports render()

Python standard library only. Base image: node:22-bookworm.
"""
import hashlib, html, json, os, re, secrets, shutil, signal, subprocess, sys, tarfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

WORK = Path(os.environ.get("WORK_DIR", "/work"))
LIBS = ("git ffmpeg fontconfig fonts-liberation fonts-noto-color-emoji libnss3 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 "
        "libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libasound2 libpango-1.0-0 libcairo2 libegl1 libgl1 libgles2 libvulkan1")
STATE = {"state": "starting", "done": 0, "total": 0, "log": [], "error": None, "report": None}
CHILD_ENV = {k: v for k, v in os.environ.items() if k not in ("TOKEN", "RUNPOD_API_KEY", "AGENT")}  # project code never sees these


def say(text):
    line = f"{time.strftime('%H:%M:%S')} {text}"
    print(line, flush=True)
    STATE["log"] = (STATE["log"] + [line])[-200:]


def sh(cmd, cwd=None, timeout=1200):
    """Run a command (a list: no shell). On a timeout the whole process tree dies. Returns (exit code, output)."""
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=CHILD_ENV, text=True, errors="replace", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out = p.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        return 124, f"timeout after {timeout} s: {' '.join(map(str, cmd))[:160]}"
    return p.returncode, (out or "").strip()


def must(cmd, what, **kw):
    code, out = sh(cmd, **kw)
    if code:
        raise RuntimeError(f"{what} failed: {out[-1500:]}")
    return out


def cores():
    """CPU cores this container may really use; os.cpu_count() shows the whole host."""
    try:
        quota, period = open("/sys/fs/cgroup/cpu.max").read().split()
        if quota != "max":
            return int(quota) / int(period)
    except (OSError, ValueError):
        pass
    try:
        quota = int(open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read())
        if quota > 0:
            return quota / int(open("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read())
    except (OSError, ValueError):
        pass
    return float(min(os.cpu_count() or 4, 16))


def frame_count(path):
    out = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", path])[1]
    return int(re.sub(r"\D", "", out) or 0)


def install_system():
    if shutil.which("ffmpeg") and shutil.which("git"):
        return
    say("installing system packages")
    os.environ["DEBIAN_FRONTEND"] = CHILD_ENV["DEBIAN_FRONTEND"] = "noninteractive"
    must(["apt-get", "update", "-qq"], "apt-get update")
    must(["apt-get", "install", "-y", "-qq", "--no-install-recommends", *LIBS.split()], "apt-get install")


INSPECT = """
import {selectComposition} from '@remotion/renderer';
import {readFileSync} from 'fs';
import {createRequire} from 'module';
const job = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const c = await selectComposition({serveUrl: job.bundle, id: job.comp, inputProps: job.props, chromiumOptions: {gl: job.gl}, timeoutInMilliseconds: 120000});
const version = JSON.parse(readFileSync(createRequire(process.cwd() + '/x.js').resolve('@remotion/renderer/package.json'), 'utf8')).version;
console.log('@@' + JSON.stringify({width: c.width, height: c.height, fps: c.fps, frames: c.durationInFrames, version}));
process.exit(0);
"""


PROBE = """
import {openBrowser} from '@remotion/renderer';
const quiet = {indent: false, logLevel: 'error', onLog: () => {}, onBrowserLog: null};
const b = await openBrowser('chrome', {chromiumOptions: {gl: process.argv[2]}});
const page = await b.newPage({...quiet, context: () => null, pageIndex: 0});
await page.goto({url: 'data:text/html,<body></body>', timeout: 20000});
const name = await page.mainFrame().evaluate(() => {
  const g = document.createElement('canvas').getContext('webgl'), x = g && g.getExtension('WEBGL_debug_renderer_info');
  return g ? g.getParameter(x ? x.UNMASKED_RENDERER_WEBGL : g.RENDERER) : 'none';
});
console.log('@@' + name);
process.exit(0);
"""


def chrome_painter(project, gl):
    """Open Chrome exactly as Remotion does and ask which device paints its pages. Empty when the question itself fails."""
    script = project / f".rcr_{secrets.token_hex(4)}.mjs"
    script.write_text(PROBE, encoding="utf-8")
    try:
        out = sh(["node", script, gl], cwd=project, timeout=60)[1]
    finally:
        script.unlink(missing_ok=True)
    found = re.search(r"@@(.+)", out)
    if not found:
        say("could not ask Chrome about the GPU: " + out[-400:])
    return found.group(1).strip() if found else ""


def render(project, job, out, price=0.0, cap=0.0, started=None):
    """Draw job['comp'] of the Remotion project in folder `project` to the MP4 `out`. Returns a report.

    job: comp (required), frames "A-B", scale, props (dict), crf, entry, audio (bool).
    price (USD per hour) and cap (USD): after a 60-frame canary, stop if the whole job would cost more than the cap.
    """
    started, project, out = started or time.time(), Path(project), Path(out)
    tmp = out.parent / ("parts_" + secrets.token_hex(4))
    tmp.mkdir(parents=True)
    try:
        return _render(project, job, out, tmp, price, cap, started)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _render(project, job, out, tmp, price, cap, started):
    comp = job["comp"]
    if not re.fullmatch(r"[A-Za-z0-9\-]+", comp):
        raise RuntimeError("composition id may contain only letters, digits and dashes")
    if not (project / "package.json").exists():
        raise RuntimeError("no package.json in the project folder")
    say("installing the project")
    must(["npm", "ci" if (project / "package-lock.json").exists() else "install", "--no-audit", "--no-fund"], "npm install", cwd=project)
    must(["npx", "remotion", "browser", "ensure"], "browser download", cwd=project)
    bundle = tmp / "bundle"
    must(["npx", "remotion", "bundle", *([job["entry"]] if job.get("entry") else []), f"--out-dir={bundle}", "--log=error"], "remotion bundle", cwd=project)

    gpu = sh(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])[1].splitlines()[0] if shutil.which("nvidia-smi") else ""
    gl, drawing = "swangle", "CPU"
    if gpu:
        painter = chrome_painter(project, "angle-egl")
        say(f"Chrome paints with: {painter or 'unknown'}")
        if "nvidia" in painter.lower():
            gl, drawing = "angle-egl", "GPU"
        elif not painter:
            gl, drawing = "angle-egl", "GPU (not confirmed)"
        else:
            say("WARNING: Chrome cannot use the GPU here, drawing on the CPU (slower)")

    props = tmp / "props.json"
    props.write_text(json.dumps(job.get("props") or {}), encoding="utf-8")
    ask, look = tmp / "ask.json", project / f".rcr_{secrets.token_hex(4)}.mjs"
    ask.write_text(json.dumps({"bundle": str(bundle), "comp": comp, "props": job.get("props") or {}, "gl": gl}), encoding="utf-8")
    look.write_text(INSPECT, encoding="utf-8")
    try:
        answer = must(["node", look, ask], f"reading composition {comp}", cwd=project, timeout=300)
    finally:
        look.unlink(missing_ok=True)
    meta = json.loads(re.search(r"@@(\{.*\})", answer).group(1))
    first, last = 0, meta["frames"] - 1
    if job.get("frames"):
        first, last = map(int, job["frames"].split("-"))
        if not 0 <= first <= last < meta["frames"]:
            raise RuntimeError(f"frames {job['frames']} outside 0-{meta['frames'] - 1}")
    total, scale = last - first + 1, float(job.get("scale") or 1)
    real = cores()
    procs, tabs = max(1, round(real / 2.5)), max(1, min(8, int(real)))  # Remotion refuses more tabs than CPU cores
    STATE.update(state="rendering", total=total, done=0)
    say(f"{comp}: {total} frames, {round(meta['width'] * scale)}x{round(meta['height'] * scale)}, {meta['fps']} fps, Remotion {meta['version']}")
    say(f"{gpu or 'no GPU'} | drawing on the {drawing} | {real:.1f} CPU cores | {procs} processes x {tabs} tabs")

    # Remotion before 4.0.424 tags JPEG-based renders bt709 but encodes them with the bt601 matrix, so colours shift. Correct the tag.
    old = tuple(int(x) for x in re.findall(r"\d+", meta["version"])[:3]) < (4, 0, 424)

    def draw(slot, s, e):
        part, seg = tmp / f"tmp_{slot}.mp4", tmp / f"seg_{s:07d}.mp4"
        code, msg = sh(["npx", "remotion", "render", bundle, comp, part, f"--frames={s}-{e}", f"--port={3100 + slot * 10}", f"--concurrency={tabs}", f"--scale={scale}", "--muted", f"--gl={gl}",
                        "--image-format=jpeg", "--jpeg-quality=90", f"--props={props}", "--timeout=180000", "--log=error", "--overwrite", "--codec=h264", "--pixel-format=yuv420p",
                        "--color-space=bt709", f"--crf={int(job.get('crf') or 19)}", "--x264-preset=fast"], cwd=project)
        if code == 0 and old:
            fixed = tmp / f"fix_{slot}.mp4"
            code, msg = sh(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", part, "-c", "copy", "-bsf:v", "h264_metadata=matrix_coefficients=6:colour_primaries=1:transfer_characteristics=1", fixed])
            if code == 0:
                fixed.replace(part)
        if code == 0 and frame_count(part) == e - s + 1:
            part.replace(seg)
            STATE["done"] += e - s + 1
            return None
        return msg[-800:] or "wrong frame count"

    # Canary: the first 60 frames go through the whole chain alone. A broken project costs cents, and the speed gives an honest estimate.
    canary, t = min(first + 59, last), time.time()
    err = draw(0, first, canary)
    if err:
        raise RuntimeError("first frames failed: " + err)
    rest = last - canary
    if rest and price and cap:
        rate = (canary - first + 1) / (time.time() - t)  # one process; the others add speed, so this is the careful side
        guess = price / 3600 * (time.time() - started + rest / (rate * max(1, procs * 0.6)) + 60)
        say(f"estimate ${guess:.3f}, limit ${cap:.2f}")
        if guess > cap:
            raise RuntimeError(f"stopped before spending more: estimate ${guess:.2f} is over the ${cap:.2f} limit")
    size = min(300, max(60, -(-rest // (procs * 2)))) if rest else 1
    chunks = [(first, canary)] + [(s, min(s + size - 1, last)) for s in range(canary + 1, last + 1, size)]
    todo, lock, bad = chunks[1:], threading.Lock(), []

    def worker(slot):
        time.sleep(slot * 1.5)
        while not bad:
            with lock:
                if not todo:
                    return
                s, e = todo.pop(0)
            for attempt in (1, 2, 3):
                began = time.time()
                try:
                    msg = draw(slot, s, e)
                except Exception as x:
                    msg = f"{type(x).__name__}: {x}"
                if not msg:
                    say(f"frames {s}-{e} ok, {(e - s + 1) / (time.time() - began):.1f} fps | {STATE['done']}/{total}")
                    break
                say(f"frames {s}-{e}, attempt {attempt} failed: {msg[:300]}")
            else:
                bad.append(f"frames {s}-{e}: {msg}")

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(min(procs, len(todo)))]
    [x.start() for x in threads]
    [x.join() for x in threads]
    if bad:
        raise RuntimeError("render failed: " + bad[0])
    seconds = time.time() - t

    STATE["state"] = "joining"
    (tmp / "list.txt").write_text("".join(f"file '{tmp}/seg_{s:07d}.mp4'\n" for s, _ in chunks), encoding="utf-8")
    sound = []
    if job.get("audio", True):
        must(["npx", "remotion", "render", bundle, comp, tmp / "sound.aac", "--codec=aac", f"--frames={first}-{last}", f"--props={props}", "--log=error", f"--gl={gl}", "--timeout=180000"], "audio", cwd=project)
        sound = ["-i", tmp / "sound.aac", "-map", "0:v", "-map", "1:a"]
    must(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", tmp / "list.txt", *sound, "-c", "copy", "-movflags", "+faststart", out], "joining")
    got = frame_count(out)
    if got != total:
        raise RuntimeError(f"final file has {got} frames, expected {total}")
    probe = json.loads(must(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate,pix_fmt,color_space,color_primaries,color_transfer", "-of", "json", out], "ffprobe"))["streams"][0]
    report = {"frames": got, **probe, "gpu": gpu, "drawn_on": drawing, "cores": round(real, 1), "draw_seconds": round(seconds), "fps_drawn": round(total / seconds, 2),
              "bytes": out.stat().st_size, "remotion": meta["version"]}
    say("finished: " + json.dumps(report))
    return report


def fetch_project(url, folder):
    """git clone --depth 1. url may end in #branch-or-tag."""
    url, _, ref = url.partition("#")
    if not url.startswith("https://"):
        raise RuntimeError("PROJECT_URL must start with https://")
    must(["git", "clone", "--quiet", "--depth", "1", *(["--branch", ref] if ref else []), "--", url, folder], "git clone")


def unpack(tar, folder):
    """Plain files only, never outside the folder. (Debian 12 has Python 3.11.2, without tarfile's own filter.)"""
    with tarfile.open(tar) as t:
        for m in t:
            if m.isfile():
                path = inside(folder, m.name)
                path.parent.mkdir(parents=True, exist_ok=True)
                with t.extractfile(m) as a, open(path, "wb") as b:
                    shutil.copyfileobj(a, b)


def inside(folder, sub):
    path = (Path(folder) / (sub or ".")).resolve()
    if not path.is_relative_to(Path(folder).resolve()):
        raise RuntimeError("project folder must stay inside the repository")
    return path


def delete_self(why):
    """Terminate this pod with the pod-scoped key Runpod puts in every pod."""
    say("deleting this pod: " + why)
    for i in range(6):
        try:
            req = urllib.request.Request("https://api.runpod.io/v2/pods/" + os.environ["RUNPOD_POD_ID"], method="DELETE",
                                         headers={"Authorization": "Bearer " + os.environ["RUNPOD_API_KEY"], "User-Agent": "remotion-cloud-router"})
            urllib.request.urlopen(req, timeout=30).read()
            return
        except Exception as e:
            say(f"delete attempt {i + 1}: {type(e).__name__} {getattr(e, 'code', '')}")
            time.sleep(5 + 5 * i)
    say("COULD NOT DELETE THE POD. Terminate it by hand: https://console.runpod.io/pods")


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    started, token = time.time(), os.environ.get("TOKEN") or secrets.token_urlsafe(24)
    url, minutes, keep = os.environ.get("PROJECT_URL"), float(os.environ.get("MAX_MINUTES") or 60), float(os.environ.get("KEEP_MINUTES") or 30)
    price, cap = float(os.environ.get("PRICE") or 0), float(os.environ.get("MAX_USD") or 0)
    tar, out, go = WORK / "in.tar.gz", WORK / "out.mp4", threading.Event()
    end = [started + minutes * 60]

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def reply(self, code, body=b"", kind="application/json", **head):
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": len(body), "Cache-Control": "no-store", **{k.replace("_", "-"): v for k, v in head.items()}}.items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, q):
            given = self.headers.get("Authorization", "").removeprefix("Bearer ") or q.get("token", [""])[0]
            return secrets.compare_digest(given.encode(), token.encode())

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/" and not self.allowed(q):
                return self.reply(200, page(None, end[0]), "text/html; charset=utf-8")
            if not self.allowed(q):
                return self.reply(401, b'{"error":"token"}')
            if u.path == "/":
                return self.reply(200, page(token, end[0]), "text/html; charset=utf-8")
            if u.path == "/status":
                return self.reply(200, json.dumps(STATE).encode())
            if u.path == "/file" and STATE["state"] == "done":
                size = out.stat().st_size
                if "offset" in q:  # router.py reads in pieces: the proxy closes connections after 100 seconds
                    with open(out, "rb") as f:
                        f.seek(int(q["offset"][0]))
                        return self.reply(200, f.read(32 << 20), "application/octet-stream")
                self.send_response(200)
                for k, v in (("Content-Type", "video/mp4"), ("Content-Length", str(size)), ("Content-Disposition", 'attachment; filename="render.mp4"')):
                    self.send_header(k, v)
                self.end_headers()
                with open(out, "rb") as f:
                    return shutil.copyfileobj(f, self.wfile, 1 << 20)
            self.reply(404, b'{"error":"not found"}')

        def do_PUT(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not self.allowed(q):
                return self.reply(401, b'{"error":"token"}')
            if go.is_set() or url:
                return self.reply(409, b'{"error":"already started"}')
            if u.path == "/upload":
                with open(tar, "r+b" if tar.exists() else "wb") as f:
                    f.seek(int(q["offset"][0]))
                    f.write(body)
                return self.reply(200, b"{}")
            if u.path == "/start":
                job = json.loads(body)
                if hashlib.sha256(tar.read_bytes()).hexdigest() != job["sha256"]:
                    return self.reply(400, b'{"error":"upload is damaged"}')
                STATE["job"] = job
                go.set()
                return self.reply(200, b"{}")
            self.reply(404, b"{}")

    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT") or 8000)), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=lambda: (wait_until(end), delete_self("time limit")), daemon=True).start()
    if url:
        say(f"progress and download: https://{os.environ.get('RUNPOD_POD_ID', 'localhost')}-8000.proxy.runpod.net/?token={token}")
    try:
        STATE["state"] = "installing"
        install_system()
        if url:
            fetch_project(url, WORK / "src")
            job = {"comp": os.environ.get("COMPOSITION") or "Main", "frames": os.environ.get("FRAMES"), "scale": os.environ.get("SCALE") or 1,
                   "props": json.loads(os.environ.get("PROPS") or "{}"), "entry": os.environ.get("ENTRY")}
            folder = inside(WORK / "src", os.environ.get("PROJECT_DIR"))
        else:
            STATE["state"] = "waiting for upload"
            go.wait()
            STATE["state"] = "installing"
            job = STATE.pop("job")
            unpack(tar, WORK / "src")
            folder = WORK / "src"
        STATE["report"] = render(folder, job, out, price, cap, started)
        STATE["report"]["sha256"] = sha256(out)
        STATE["state"] = "done"
    except Exception as e:
        say(f"ERROR {e}")
        STATE.update(state="failed", error=str(e)[-2000:])
    if url:
        end[0] = min(end[0], time.time() + keep * 60)
        say(f"this pod deletes itself in {(end[0] - time.time()) / 60:.0f} minutes")
    while True:
        time.sleep(60)


def wait_until(end):
    while time.time() < end[0]:
        time.sleep(5)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def page(token, end):
    s = STATE
    link = f'<p><a class="b" href="/file?token={html.escape(token)}">Download MP4</a></p>' if token and s["state"] == "done" else ""
    log = f"<pre>{html.escape(chr(10).join(s['log'][-40:]))}</pre>" if token else "<p>Open the link printed in the pod's log to see details and download the video.</p>"
    return (f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta http-equiv="refresh" content="10"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(s['state'])} | remotion-cloud-router</title><style>body{{font:16px/1.5 system-ui;max-width:900px;margin:40px auto;padding:0 20px;background:#0e1117;color:#fff}}progress{{width:100%;height:18px}}
pre{{background:#1a212d;padding:16px;overflow:auto;border-radius:8px}}.b{{background:#43e7e6;color:#0e1117;padding:12px 20px;border-radius:8px;font-weight:700;text-decoration:none}}</style>
<h1>{html.escape(s['state'])}</h1><progress max="{s['total'] or 1}" value="{s['done']}"></progress><p>{s['done']} / {s['total']} frames. This pod deletes itself in {max(0, (end - time.time()) / 60):.0f} minutes.</p>{link}{log}</html>""").encode()


if __name__ == "__main__":
    main()
