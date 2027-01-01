# Setup guide for AI coding agents

A user gave you the link of this repository and asked you to set it up for their project. They may not know how to code. Talk to them in their language.

1. Find the user's Remotion project: a folder whose `package.json` depends on `remotion`. If there is none, say so and offer to render `example/` first.
2. Check `python --version` (3.10 or newer). Clone this repository next to the project, not inside it. There is nothing to install with pip.
3. Copy `.env.example` to `.env`. Ask the user to open `.env` and paste their Runpod API key there themselves. They must not paste the key into the chat. Do not read `.env`, print it or commit it.
4. Run `python -m unittest discover tests`, then `python router.py plan`. Both are free. Show the user the cards, the hourly prices and how long the budget lasts.
5. Find the composition id in the project, normally in `src/Root.tsx`.
6. Rendering costs money. Tell the user the `--max-usd` limit and get a yes before each paid run. Start small: `python router.py render --dir <project> --comp <Id> --frames 0-89 --out test.mp4 --max-usd 0.10`
7. Check the last lines. `pod deleted and checked` must be there. If it is not, run `python router.py clean` and ask the user to look at https://console.runpod.io/pods
8. When the test is good, render the whole video without `--frames`.

Do not raise `--max-usd` or `--max-hourly` on your own. Do not delete pods whose name does not start with `rcr-`.

All options are in [README.md](README.md), in Turkish in [README.tr.md](README.tr.md).
