"""Runpod Serverless worker for the Runpod Hub. Uses the same render() as the pod."""
import base64, os, shutil, sys, tempfile, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "pod"))
import agent  # noqa: E402

INLINE = 7_000_000  # bytes; bigger files need upload_url


def handler(event):
    x = event["input"]
    work = Path(tempfile.mkdtemp(prefix="rcr_"))
    try:
        src = work / "src"
        if x.get("project_url"):
            agent.fetch_project(x["project_url"], src)
        else:
            shutil.copytree(Path(__file__).resolve().parent / "example", src, ignore=shutil.ignore_patterns("node_modules"))
        out = work / "out.mp4"
        report = agent.render(agent.inside(src, x.get("project_dir")), {"comp": x.get("composition", "Main"), "frames": x.get("frames"), "scale": x.get("scale", 1), "props": x.get("props"),
                                                                        "crf": x.get("crf"), "entry": x.get("entry"), "audio": x.get("audio", True)}, out)
        if x.get("upload_url"):  # presigned PUT link of S3, R2, ...
            if not x["upload_url"].startswith("https://"):
                return {"error": "upload_url must start with https://"}
            with open(out, "rb") as f:
                req = urllib.request.Request(x["upload_url"], data=f, method="PUT", headers={"Content-Type": "video/mp4", "Content-Length": str(out.stat().st_size)})
                urllib.request.urlopen(req, timeout=900).read()
        elif out.stat().st_size <= INLINE:
            report["video_base64"] = base64.b64encode(out.read_bytes()).decode()
        else:
            return {"error": f"video is {out.stat().st_size / 1e6:.0f} MB; send upload_url (a presigned PUT link) for files over 7 MB"}
        return report
    except Exception as e:
        return {"error": str(e)[-2000:]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    import runpod
    runpod.serverless.start({"handler": handler})
