#!/usr/bin/env python3
"""remotion-cloud-router: draw a Remotion video on a rented Runpod GPU, download it, delete the GPU.

  python router.py plan                                              cheapest suitable cards right now (free)
  python router.py render --dir my-project --comp Main --out out.mp4 draw a composition
  python router.py clean                                             delete pods this tool left behind

Python 3.10+, standard library only. The key comes from RUNPOD_API_KEY or from a .env file next to this script.
"""
import argparse, base64, datetime as dt, hashlib, io, json, os, secrets, sys, tarfile, tempfile, time, urllib.error, urllib.request, uuid, zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
API, PREFIX, IMAGE = "https://api.runpod.io", "rcr-", "node:22-bookworm"
SKIP_DIRS = {"node_modules", ".git", "out", "build", "dist", ".next", ".remotion", ".vscode", ".idea", "__pycache__"}
SLOW = ("RTX 2000 Ada",)  # measured: 1-2 fps at 4K
PIECE = 32 << 20


def say(m):
    print(f"{time.strftime('%H:%M:%S')} {m}", flush=True)


def setting(name, default=None):
    if os.environ.get(name):
        return os.environ[name]
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, eq, v = line.partition("=")
            if eq and k.strip() == name and v.strip():
                return v.strip().strip("\"'")
    return default


def call(method, path, body=None):
    key = setting("RUNPOD_API_KEY")
    if not key:
        sys.exit("RUNPOD_API_KEY is missing. Copy .env.example to .env and put your key there: https://console.runpod.io/user/settings")
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "remotion-cloud-router"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Runpod {method} {path.split('?')[0]}: HTTP {e.code} {e.read().decode(errors='replace')[:300]}") from None


def choose(gpus, max_hourly, min_vcpu=8, only=None):
    """Cards in stock under the hourly limit, best price per CPU core first. Chrome tabs need cores; the GPU only paints."""
    rows = []
    for g in gpus:
        price, label = g["price"]["secure"], f"{g['id']} {g['name']}"
        vcpu = g.get("minVcpuCount") or 0
        if g["manufacturer"] != "NVIDIA" or not g["secure"] or not 0 < (price or 0) <= max_hourly or g["memory"] < 12 or "MIG" in label:
            continue
        if g.get("availability", "NONE") == "NONE" or vcpu < min_vcpu or any(x in label for x in SLOW) or (only and only.lower() not in label.lower()):
            continue
        rows.append({"id": g["id"], "price": price, "vcpu": vcpu, "memory": g["memory"]})
    return sorted(rows, key=lambda r: (r["price"] / r["vcpu"], r["price"]))


def cards(a):
    return choose(call("GET", "/v2/catalog/gpus?include=AVAILABILITY&product=POD&cloud=SECURE")["gpus"], a.max_hourly, a.min_vcpu, a.gpu)


def limit_minutes(cap, price, asked=None):
    """Longest life the budget allows, one minute short of the cap."""
    return int(min(asked or 1e9, cap / price * 60 - 1))


def delete_pod(pod_id):
    """Delete, then prove it."""
    for i in range(8):
        for method in ("DELETE", "GET"):
            try:
                if call(method, f"/v2/pods/{pod_id}").get("status") == "TERMINATED":
                    return True
            except RuntimeError as e:
                if "HTTP 404" in str(e):
                    return True
            except OSError:
                pass
        time.sleep(3 + 3 * i)
    say(f"WARNING: could not delete pod {pod_id}. Terminate it by hand: https://console.runpod.io/pods")
    return False


def our_pods():
    r = call("GET", "/v2/pods")
    rows = r if isinstance(r, list) else r.get("pods", r.get("data", []))
    return [p for p in rows if p["name"].startswith(PREFIX) and p.get("status") != "TERMINATED"]


def packed(path):
    """False for folders that are rebuilt on the pod and for secrets: .env files never leave your computer."""
    name = path.name.lower()
    return not (name in SKIP_DIRS or (name.startswith(".env") and name != ".env.example") or name.endswith((".pem", ".key")) or name == ".npmrc")


def pack(folder, out):
    def add(t, path):
        for x in sorted(path.iterdir()):
            if not packed(x) or x.is_symlink():
                continue
            if x.is_dir():
                add(t, x)
            else:
                t.add(x, x.relative_to(folder).as_posix(), recursive=False)
    with tarfile.open(out, "w:gz", compresslevel=3) as t:
        add(t, folder)


class Pod:
    """Talks to agent.py inside the pod through Runpod's HTTPS proxy."""
    def __init__(self, pod_id, token):
        self.url, self.token = f"https://{pod_id}-8000.proxy.runpod.net", token

    def ask(self, method, path, body=None, tries=6):
        for i in range(tries):
            try:
                req = urllib.request.Request(self.url + path, data=body, method=method, headers={"Authorization": "Bearer " + self.token, "User-Agent": "Mozilla/5.0 remotion-cloud-router"})
                with urllib.request.urlopen(req, timeout=95) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 409):
                    raise RuntimeError(f"pod answered {e.code}: {e.read().decode(errors='replace')[:200]}") from None
                last = e
            except OSError as e:
                last = e
            if i + 1 < tries:
                time.sleep(3 + 2 * i)
        raise OSError(f"pod does not answer: {last}")

    def status(self, tries=6):
        return json.loads(self.ask("GET", "/status", tries=tries))


def start(name, a, token):
    agent = base64.b64encode(zlib.compress((HERE / "pod" / "agent.py").read_bytes(), 9)).decode()
    rows = cards(a)
    if not rows:
        raise RuntimeError(f"no suitable card in stock under ${a.max_hourly:.2f}/hour. Try later, or raise --max-hourly.")
    for c in rows:
        minutes = limit_minutes(a.max_usd, c["price"], a.max_minutes)
        if minutes < 4:
            continue
        # Runpod stops the pod by itself at stopAt, even if this computer and the pod both lose the network.
        stop = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes + 3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        began = time.time()
        try:
            pod = call("POST", "/v2/pods", {
                "name": name, "cloud": "SECURE", "image": IMAGE, "gpu": {"id": c["id"], "count": 1}, "disk": a.disk, "ports": ["8000/http"], "stopAt": stop, "restarts": {"policy": "NEVER"},
                "env": {"AGENT": agent, "TOKEN": token, "MAX_MINUTES": str(minutes), "PRICE": str(c["price"]), "MAX_USD": str(a.max_usd), "NVIDIA_DRIVER_CAPABILITIES": "all"},
                "entrypoint": ["python3", "-c"], "cmd": ["import os,zlib,base64;open('/agent.py','wb').write(zlib.decompress(base64.b64decode(os.environ['AGENT'])));os.execvp('python3',['python3','-u','/agent.py'])"]})
        except RuntimeError as e:
            if "HTTP 401" in str(e) or "HTTP 403" in str(e):
                raise
            say(f"{c['id']}: {'just sold out' if 'no longer any instances' in str(e) else e}")
            continue
        say(f"pod {pod['id']} | {c['id']} | {c['vcpu']} vCPU | ${c['price']:.2f}/hour | lives at most {minutes} min (${c['price'] * minutes / 60:.2f})")
        return pod["id"], c, began, minutes
    raise RuntimeError("no card could be rented within the budget")


def render(a):
    folder, out = Path(a.dir).resolve(), Path(a.out).resolve()
    if not (folder / "package.json").exists():
        sys.exit(f"{folder} has no package.json")
    props = json.loads(Path(a.props).read_text(encoding="utf-8")) if a.props else {}
    name, token, pod_id, card, began, code, used = PREFIX + uuid.uuid4().hex[:10], secrets.token_urlsafe(24), None, None, 0, 1, 0.0
    with tempfile.TemporaryDirectory() as tmp:
        tar = Path(tmp) / "in.tar.gz"
        pack(folder, tar)
        data = tar.read_bytes()
        say(f"project packed: {len(data) / 1e6:.1f} MB")
        try:
            pod_id, card, began, minutes = start(name, a, token)
            pod = Pod(pod_id, token)
            while time.time() - began < min(600, minutes * 60):
                try:
                    pod.status(tries=1)
                    break
                except OSError:
                    time.sleep(4)
            else:
                raise RuntimeError("the pod did not start in 10 minutes")
            say(f"pod ready after {time.time() - began:.0f} s, uploading")
            for i in range(0, len(data), PIECE):
                pod.ask("PUT", f"/upload?offset={i}", data[i:i + PIECE])
            pod.ask("PUT", "/start", json.dumps({"sha256": hashlib.sha256(data).hexdigest(), "comp": a.comp, "frames": a.frames, "scale": a.scale, "props": props, "crf": a.crf,
                                                 "entry": a.entry, "audio": not a.no_audio}).encode())
            shown = set()
            while True:
                if time.time() - began > minutes * 60:
                    raise RuntimeError(f"budget used up after {minutes} min")
                s = pod.status()
                for line in s["log"]:
                    if line not in shown:
                        shown.add(line)
                        print("   " + line, flush=True)
                if s["state"] == "failed":
                    raise RuntimeError(s["error"])
                if s["state"] == "done":
                    break
                time.sleep(4)
            want, out_tmp, h = s["report"], out.with_name(out.name + ".part"), hashlib.sha256()
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out_tmp, "wb") as f:
                while f.tell() < want["bytes"]:
                    piece = pod.ask("GET", f"/file?offset={f.tell()}")
                    if not piece:
                        raise RuntimeError("download ended early")
                    f.write(piece)
                    h.update(piece)
            if h.hexdigest() != want["sha256"]:
                raise RuntimeError("downloaded file is damaged")
            os.replace(out_tmp, out)
            code = 0
        except (RuntimeError, OSError) as e:
            say(f"ERROR {e}")
        except KeyboardInterrupt:
            say("stopped by you")
        finally:
            # A create call can time out here and still start a pod, so look for it by name too.
            ids = {pod_id} if pod_id else set()
            try:
                ids |= {p["id"] for p in our_pods() if p["name"] == name}
            except (RuntimeError, OSError) as e:
                say(f"could not list pods: {e}")
            gone = [delete_pod(i) for i in ids]
            if card:
                used = card["price"] * (time.time() - began) / 3600
            if ids:
                say("pod deleted and checked" if all(gone) else "A POD MAY STILL BE RUNNING")
                code = code if all(gone) else 2
    if code == 0:
        say(f"DONE {out} | {want['frames']} frames, {want['width']}x{want['height']}, {want['color_space']} | drawn on the {want['drawn_on']} at {want['fps_drawn']} fps | "
            f"{(time.time() - began) / 60:.1f} min, about ${used:.3f}")
    elif card:
        say(f"no video. Spent about ${used:.3f}")
    return code


def plan(a):
    rows = cards(a)
    for c in rows[:8]:
        say(f"{c['id']:<46} {c['vcpu']:>3} vCPU {c['memory']:>4} GB  ${c['price']:.2f}/hour  {limit_minutes(a.max_usd, c['price'], a.max_minutes):>4} min for ${a.max_usd:.2f}")
    if not rows:
        say(f"no suitable card in stock under ${a.max_hourly:.2f}/hour")
    return 0


def clean(a):
    pods = our_pods()
    ok = [delete_pod(p["id"]) for p in pods]
    say(f"{sum(ok)} of {len(pods)} pods deleted")
    return 0 if all(ok) else 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("render", render), ("plan", plan), ("clean", clean)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        if name == "clean":
            continue
        s.add_argument("--max-usd", type=float, default=float(setting("MAX_USD", 0.5)), help="most this render may cost (default 0.50)")
        s.add_argument("--max-hourly", type=float, default=float(setting("MAX_HOURLY_USD", 0.75)), help="dearest card to rent, USD per hour (default 0.75)")
        s.add_argument("--max-minutes", type=int, help="delete the pod after this long at the latest")
        s.add_argument("--min-vcpu", type=int, default=8, help="fewest CPU cores (default 8)")
        s.add_argument("--gpu", help="only cards whose name contains this text")
        if name == "render":
            s.add_argument("--dir", required=True, help="Remotion project folder")
            s.add_argument("--comp", required=True, help="composition id")
            s.add_argument("--out", required=True, help="MP4 to write")
            s.add_argument("--frames", help="only these frames, for example 0-89")
            s.add_argument("--scale", type=float, default=1, help="2 draws a 1080p composition at 4K")
            s.add_argument("--props", help="JSON file with input props")
            s.add_argument("--entry", help="entry file when it is not found automatically")
            s.add_argument("--crf", type=int, default=19, help="H.264 quality, lower is better (default 19)")
            s.add_argument("--no-audio", action="store_true")
            s.add_argument("--disk", type=int, default=30, help="pod disk, GB (default 30)")
    a = p.parse_args(argv)
    try:
        return a.fn(a)
    except (RuntimeError, OSError) as e:
        say(f"ERROR {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
