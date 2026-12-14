# free247editor

A free, open-source personal video editor that runs inside your AI coding agent: Claude Code,
Codex, Cursor, Antigravity, Gemini CLI, GitHub Copilot, Windsurf, and others that support
[Agent Skills](https://agentskills.io).

Drop in a raw video and say **"edit this"**. You get back a cut, captioned edit with motion
graphics, zoom-ins, and sound. Then give notes in plain words (English, Tagalog, Taglish),
the way you would to a human editor. Lasting notes become rules it follows on every
future edit, so it learns your style.

## Setup (once)

### One paste (installs everything)

Mac: open Terminal and paste:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/jcpgutierrez/free247editor/main/install/install-mac.sh)"
```

Windows: open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/jcpgutierrez/free247editor/main/install/install-windows.ps1 | iex
```

It installs Python, FFmpeg, Node, Git, Pillow and HyperFrames, puts this editor in your
Documents folder, picks the graphics engine for your computer's RAM, and renders a test video.
If you bought Dropcut, download its zip first: the installer finds it in Downloads and connects it.

### One prompt

Open your agent in any folder (for example `claude` or `codex` in a terminal, or a new chat
in Cursor or Antigravity) and paste:

```text
Set up free247editor for me. Clone https://github.com/jcpgutierrez/free247editor.git into my
Documents folder (install Git first if it is missing, after asking me). Then follow the
"start" steps in its skill, .agents/skills/free247editor/SKILL.md: run node setup.mjs from
that folder, install anything it reports missing after asking me, help me choose free
transcription (a Groq key, which you get for me if you have browser tools such as Claude in
Chrome, or local faster-whisper), open the test video, and walk me through style setup. When
you finish, tell me the full path of the inbox folder and remind me to open my agent in the
free247editor folder from now on.
```

From then on, open your agent in the `free247editor` folder so it finds the skill. The
Claude desktop app works too: in its Code tab, pick Local and the folder.

### Step by step

1. **Get it.** `git clone https://github.com/jcpgutierrez/free247editor.git`, or use
   *Code > Download ZIP* on GitHub and unzip it.
2. **Open the folder in your agent.** In a terminal: `cd free247editor` then `claude` or
   `codex`. In Cursor, Antigravity, or Windsurf, open the folder as the workspace.
3. **Type `start`.** The agent checks your computer, installs what is missing (with your OK),
   renders a test video, and asks a few questions about your style.

## Editing

1. Put a raw video in the `inbox` folder, or drag it into the agent's chat.
2. Say **"edit this"**.
3. Watch the draft from `outbox`, say what to change, and repeat until you say "final".

Plain words are enough; every agent picks the skill from its description. You can also call
it by name: `/free247editor` in Claude Code and Cursor, `$free247editor` in Codex.

Vertical 9:16 for Reels, TikTok, and Shorts by default. Ask for a horizontal version for
YouTube and it gets its own framing and text placement.

## What it does

| | |
| --- | --- |
| Cuts | Removes dead air, breaths, false starts, and retakes |
| Captions | Word by word, bold key words, key-word pills, or subtitles, in your position and colors |
| Hook | Big text in the first 3 seconds, if you want it |
| Motion graphics | Animated cards, pop-up clips, and overlays (HyperFrames + GSAP) on 16 GB or more; frame-by-frame Pillow motion graphics (pop-in titles, kinetic words, counters, progress bars, animated lists, icons) under 16 GB, so it runs smoothly on an 8 GB laptop |
| Camera | Zoom-ins and reframing that keep your face clear |
| Color | Natural, warm, cool, black and white, or orange and teal |
| Sound | Sound effects and a music bed from files you put in `my-sounds` |
| Learning | Your notes are saved as rules in `my-rules.md` and applied every time |
| Review tool | **RVS**: watch a draft, press N to pin a note to the exact second, then hand the notes to your agent |

## Reviewing drafts with RVS

`tools/rvs/RVS.html` is a one-file review tool. Double-click it to open it in your browser (no
install, no account, nothing uploaded; your notes stay on your computer).

It works only with free247editor: RVS collects your notes, and your agent makes the edits.

1. Drag a draft from `outbox/` onto the page, or click **Open video**.
2. Play it. Where something needs a fix, press **N** and write the change in plain words.
3. Send the notes to your agent, either way:
   - **Connect folder** (Chrome or Edge, once): pick this free247editor folder. Every note saves
     into `rvs-notes/` by itself. Then tell your agent **"check my revisions"**. It edits, renders
     the next version, and its replies show up under your notes in RVS.
   - **Copy notes** and paste them into your agent's chat.

Click **How to use** inside RVS for the same steps with pictures. Shortcuts: N add note, Space
play/pause, arrow keys 1 second, Enter save.

## What you need

- **An AI coding agent that can run terminal commands**, such as Claude Code (paid Claude
  plan; Pro works, Max is better if you edit often), Codex, Cursor, Antigravity, Gemini CLI,
  GitHub Copilot agent mode, or Windsurf. Editing uses a lot of usage. Codex blocks internet
  in its sandbox by default, so approve network access when setup or transcription asks.
- **Node.js 22+, Git, FFmpeg, Python 3.9+, and Chrome.** Setup tells you what is missing and the agent can
  install it for you.
- **Transcription, free either way:** a free [Groq](https://console.groq.com/keys) key
  (fast, best for Taglish), or [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
  on your own computer (`pip install faster-whisper`, needs Python).
- About 1 GB of disk space.

Tested on Windows 11 with Claude Code (setup, test render, transcription, and the cutting
tools). The other agents read the same standard files but are not tested yet. The editing
engine is cross-platform, so macOS and Linux should work, but they are not tested yet either.

## Costs

The software is free. You pay only for your agent's plan. Groq's free tier covers normal
use. The agent will never call a paid service (ElevenLabs, Kie.ai, or others) without asking.

## How each agent finds it

The whole editor is one skill, `.agents/skills/free247editor/SKILL.md`, in the shared
Agent Skills folder that Codex, Cursor, Antigravity, Gemini CLI, GitHub Copilot, Windsurf,
and OpenCode read. Claude Code reads skills only from `.claude/skills/`, so a short copy
there points to the same file. `AGENTS.md`, which `CLAUDE.md` imports, tells every agent to
use the skill. Edit only `.agents/skills/free247editor/SKILL.md`; if you change its
description, copy the new one into `.claude/skills/free247editor/SKILL.md` too.

## Graphics engine

Setup checks your RAM. Under 16 GB it uses the light engine (`tools/light/light.py`: ffmpeg +
Pillow). 16 GB or more it uses HyperFrames. The choice is saved in `editor-settings.json`. To
switch, tell your agent "use light graphics" or "use HyperFrames", or run
`node setup.mjs --graphics pillow` (or `hyperframes`).

## Not included

- An exported CapCut project. You get the MP4 plus the editable HyperFrames project in
  `kit/video-projects/<name>`; open it in HyperFrames Studio with `npx hyperframes preview`.
- Stock music or footage. Bring your own into `my-sounds` and `inbox`.
- Posting. It never uploads your videos anywhere.

## Folders

```
free247editor/
  .agents/skills/    the free247editor skill: how your agent runs the editor
  .claude/skills/    pointer to that skill for Claude Code
  AGENTS.md          tells every agent to use the skill (CLAUDE.md imports it)
  setup.mjs          one-time setup (safe to re-run)
  tools/             free transcription, and RVS (tools/rvs/RVS.html) for reviewing drafts
  inbox/             your raw videos
  outbox/            drafts and finals
  my-style.md        your style (created at setup, stays private)
  my-rules.md        rules learned from your notes (stays private)
  my-sounds/         your music and sound effects
  kit/               the editing engine (installed by setup)
```

Your footage, renders, style, rules, and key are in `.gitignore` and never leave your computer.

## Updating the engine

Setup installs a pinned version of the engine. To move to a newer one, change `KIT_COMMIT` in
`setup.mjs`, move any projects you want to keep out of `kit/video-projects`, delete `kit/`, and
type `start` again. Your style, rules, inbox, and outbox are untouched.

## Credits

The editing engine is [Herk Edit Kit](https://github.com/nateherkai/herk-edit-kit) by
Nate Herk (MIT), built on [HyperFrames](https://github.com/heygen-com/hyperframes) and
[GSAP](https://gsap.com/). Setup downloads it from its own repository; it is not copied
here. The AI Automation Society brand assets inside that kit belong to their owner and are
not licensed for reuse.

free247editor is not affiliated with Nate Herk, HeyGen, or any of the AI agent makers.

## License

MIT. See [LICENSE](LICENSE).
