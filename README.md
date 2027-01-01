# remotion-cloud-router

Render a [Remotion](https://www.remotion.dev) video in 4K on a rented [Runpod](https://runpod.io?ref=tn5iu6k6) GPU, get the MP4 back, and have the GPU deleted for you.

[Türkçe](README.tr.md)

```bash
git clone https://github.com/newtrenddiscover-alt/remotion-cloud-router
cd remotion-cloud-router
cp .env.example .env          # put your Runpod API key in it
python router.py plan         # free: which cards are in stock, and how long your budget lasts
python router.py render --dir example --comp Main --out example.mp4
```

Not a coder? Give this repository's link to your AI coding agent (Claude Code, Codex, Antigravity) and write: "Set this up for my project." It will follow [AGENTS.md](AGENTS.md). Put your Runpod key into the `.env` file yourself, never into the chat.

You need Python 3.10 or newer and a Runpod key. You do not need Node, Docker, AWS or a GPU.

## What one real run looks like

The example in this repository (90 frames, 3840x2160, 30 fps), run on 1 January 2027:

```text
12:20:23 project packed: 0.0 MB
12:20:26 pod i0n5pnl50s0x6w | NVIDIA RTX A4000 | 8 vCPU | $0.25/hour | lives at most 11 min ($0.05)
12:20:43 pod ready after 19 s, uploading
   09:20:29 installing system packages
   09:21:30 installing the project
   09:22:06 Chrome paints with: ANGLE (NVIDIA Corporation, NVIDIA RTX A4000/PCIe/SSE2, OpenGL ES 3.2)
   09:22:07 Main: 90 frames, 3840x2160, 30 fps, Remotion 4.0.548
   09:22:07 NVIDIA RTX A4000 | drawing on the GPU | 6.8 CPU cores | 3 processes x 6 tabs
   09:22:19 estimate $0.012, limit $0.05
   09:22:27 frames 60-89 ok, 3.7 fps | 90/90
12:22:33 pod deleted and checked
12:22:33 DONE example.mp4 | 90 frames, 3840x2160, bt709 | drawn on the GPU at 4.41 fps | 2.1 min, about $0.009
```

Most of a short run is start-up. Longer videos use the card better: our own lessons of 15,000 to 17,000 4K frames took about 9 minutes and cost $0.08 to $0.10 each with the program this tool was extracted from.

## Your own project

```bash
python router.py render --dir ../my-video --comp MyComposition --out my-video.mp4
```

| Option | What it does |
|---|---|
| `--max-usd 0.50` | The most this render may cost. Also settable in `.env`. |
| `--max-hourly 0.75` | The dearest card to rent, in USD per hour. |
| `--frames 0-89` | Draw only these frames. Try this first. |
| `--scale 2` | Draw a 1080p composition at 4K. |
| `--props props.json` | Input props for the composition. |
| `--gpu "RTX A5000"` | Only cards whose name contains this text. |
| `--no-audio` | Skip the audio track. |
| `--crf 19` | H.264 quality. Lower is better and bigger. |

`python router.py clean` deletes any pod this tool left behind. It touches only pods whose name starts with `rcr-`.

## What it does for you

- **Draws on the GPU.** Chrome runs with `--gl=angle-egl`. Before drawing, the pod asks Chrome which device paints its pages and prints the answer. On one of our RTX 4090 pods a 4K lesson drew at 21 fps this way and at 7 fps on the CPU. Your number depends on your composition and on the card's CPU cores.
- **Splits the work.** Several Remotion processes each draw chunks of up to 300 frames. A failed chunk is drawn again, up to three times. The chunks are joined without re-encoding.
- **Stops at your budget.** The first 60 frames are drawn alone. If the estimate for the rest is over `--max-usd`, it stops there.
- **Checks the result.** `ffprobe` counts the frames of every chunk and of the final file. The download is checked with SHA-256.
- **Keeps colours right.** Output is bt709. Remotion before 4.0.424 labels some files bt709 although they use the bt601 matrix; the label is corrected.
- **Always deletes the GPU.** See below.

## The four ways the pod gets deleted

A forgotten GPU keeps billing, so there is more than one guard:

1. `router.py` deletes the pod in a `finally` block: after success, after an error and after Ctrl+C. Then it asks Runpod whether the pod is really gone.
2. The pod deletes itself when its time limit is reached, even if your computer is off.
3. Runpod stops the pod at a fixed time (`stopAt`) that is set when the pod is created.
4. `python router.py clean`.

If all of that fails you see a warning with the link to [your pods](https://console.runpod.io/pods).

## Runpod template (no Python needed)

[**Open the template on Runpod**](https://console.runpod.io/deploy?template=5ceca5259y&ref=tn5iu6k6)

Set these variables, then deploy:

| Variable | Meaning |
|---|---|
| `PROJECT_URL` | Public git URL of your Remotion project. Add `#branch` for a branch or tag. |
| `COMPOSITION` | Composition id. |
| `PROJECT_DIR` | Folder inside the repository, if the project is not at the top. |
| `FRAMES`, `SCALE`, `PROPS` | Optional: `0-89`, `2`, `{"title":"Hi"}` |
| `KEEP_MINUTES` | How long the finished video waits for you. Default 30. |
| `MAX_MINUTES` | The pod deletes itself after this long, finished or not. Default 60. |

The pod's log prints a private link with progress and a download button. Download the video before the time is up: the file goes away with the pod.

## Runpod Serverless / Hub

`handler.py`, `Dockerfile` and `.runpod/` follow the [Hub publishing guide](https://docs.runpod.io/hub/publishing-guide). Input:

```json
{"input": {"project_url": "https://github.com/you/your-video", "composition": "Main", "scale": 1, "upload_url": "https://presigned-put-link"}}
```

Files up to 7 MB come back as `video_base64`. Bigger ones need `upload_url`, a presigned PUT link of S3, R2 or similar. This worker is new: the command line and the template have been run on real GPUs, the Serverless worker has not yet.

## Security

- Your API key stays on your computer. The pod does not receive it.
- `.env` files, `.npmrc`, `*.pem`, `*.key`, `.git` and `node_modules` are not uploaded. Everything else in the project folder is, so check it first.
- Upload, status and download need a random token that is made new for every run.
- The pod runs the install scripts of your project. Render only projects you trust.

## Limits

- Remotion only. HyperFrames and other tools are not supported.
- npm projects. Other lock files are ignored and dependencies come from `package.json`.
- H.264 MP4 without transparency.
- Cost is price per hour times the pod's life, measured here. Your Runpod billing page is the final word.

Remotion has its own [licence](https://www.remotion.dev/license); companies above a certain size need a paid one. This tool is MIT licensed and is not affiliated with Remotion or Runpod.

The Runpod links here are referral links. New users who sign up with Google and load at least $10 get at least $5 in credit, and so do we ([terms](https://docs.runpod.io/accounts-billing/referrals)).

## Tests

```bash
python -m unittest discover tests     # free, no network
```
