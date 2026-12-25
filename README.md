<p align="center"><img src="assets/banner.svg" width="100%" alt="borrowram: a ram carries an 8 GB crate from a small laptop to a stable with 12 GB free"></p>

<p align="center">
  <a href="https://github.com/technoob05/borrowram/actions/workflows/tests.yml"><img src="https://github.com/technoob05/borrowram/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/technoob05/borrowram/releases"><img src="https://img.shields.io/github/v/release/technoob05/borrowram?color=e4472e" alt="release"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-3b6ea8" alt="Python 3.9 or later">
  <img src="https://img.shields.io/badge/dependencies-none-2f7d5b" alt="no dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-1b2430" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="#try-it-in-a-minute">Try it</a> · <a href="#let-claude-code-use-it">Use it with Claude Code</a> · <a href="#commands">Commands</a> · <a href="#limits">Limits</a> · <a href="#fair-use">Fair use</a>
</p>

Coding agents start builds, renders and transcriptions without checking whether your laptop can hold them. `borrowram` checks first. When memory is low, it stops the heavy command and tells the agent to run it on a free Colab, Kaggle or GitHub machine. The output, the exit code and the changed files come back to your folder.

<p align="center"><img src="assets/steps.svg" width="100%" alt="1. A heavy job starts. 2. The ram takes it away. 3. The results come home."></p>

It is one Python file with no dependencies. You need no server and no card.

## Try it in a minute

You need [uv](https://docs.astral.sh/uv/) and a Google account. The first run asks you to sign in to Colab.

```sh
uv tool install google-colab-cli
uv tool install git+https://github.com/technoob05/borrowram
borrowram demo
```

![borrowram demo: a laptop with 3.9 GB available runs an 8 GB job on a free Colab machine in 26 seconds](demo/demo.svg)

The demo holds 8 GB of memory on a free machine and brings one small file back. It sends nothing of yours and changes no settings.

## Which machine

| | Memory | GPU | Good for | Sign in with |
|---|---|---|---|---|
| Colab (default) | 12 GB | T4 with `--gpu` | Scripts, renders, transcription | `colab` command line tool |
| Kaggle | 31 GB | Not used here | Data and machine learning jobs that need more memory | `kaggle` command line tool |
| GitHub Actions | 8 GB private, 16 GB public | No | The repo's own builds and tests | `gh auth login` |

Choose with `--on colab`, `--on kaggle` or `--on github`. Without `--on`, builds and tests in a repo with a `.borrowram.json` file go to GitHub and everything else goes to Colab.

## Let Claude Code use it

```sh
borrowram install --sandbox
borrowram init --everywhere --never ~/private-folder
```

`install` adds one check to `~/.claude/settings.json` and keeps a copy of the old file. `--sandbox` lets only `borrowram run` and `borrowram transcribe` work outside Claude's command sandbox, which otherwise blocks the sign-in tools on a Mac. Files in a `--never` folder are never sent. To turn the check on for one repo only, run `borrowram init` there instead.

Claude may still ask before it sends a file. That is on purpose: you decide what leaves your laptop. To agree in advance, say this in your prompt. You can also put it in your own `CLAUDE.md`. We tested both:

> When borrowram stops a heavy command, run the `borrowram` command it suggests without asking me. I agree to send the files that command needs to my Colab or GitHub account.

For Kaggle, install and sign in to the `kaggle` tool. For GitHub, run `gh auth login`.

## Commands

```sh
borrowram run -- python3 heavy.py
borrowram run --gpu -- python3 train.py
borrowram transcribe talk.mp4 --format srt
borrowram slim CHAT_ID
borrowram doctor
borrowram pause 30
borrowram demo
```

**run** keeps the same folder paths on the other machine. It sends your folder, the files your command names, and the files your scripts name or import. Lean, LaTeX and Blender are installed there when the command needs them.

**transcribe** runs Whisper large v3 turbo on a free GPU, so no model is loaded on your laptop. It writes the text next to each file.

**doctor** groups memory use by app and looks for the cause of VS Code extension crashes. See the next section.

**pause** turns the check off for some minutes. `borrowram pause 0` turns it on again.

**slim** copies a long Claude Code chat from its last `/compact` on. Our 110 MB chat became 2.2 MB, and Claude loaded the same 62.8k message tokens. It did not lower VS Code's memory in our test. The old chat is not changed, and the copy does not show earlier messages.

## When VS Code is the problem

VS Code runs all extensions of a window in one process. If one extension fills it, they all crash, and any agent in that window stops. `borrowram doctor` counts these crashes for the last 7 days and names one likely cause.

That one is Clusage 6.0.0, an extension that shows Claude usage. Each time a chat file changes, it reads every chat again, and it does not wait for the last read to end. We ran its reader on 7.1 GB of chats:

| One new read every 4 seconds | Reads finished | Most reads at once | Most memory |
|---|---|---|---|
| As it is, 7 minutes | 0 | 102 | over 2 GB, still growing |
| Waiting for the last read, 2.5 minutes | 8 | 1 | under 0.4 GB |

We measured one extension process at 4.2 GB a few minutes before it crashed. That fits, but it does not prove that Clusage caused every crash. With few chats you may never notice. With many, disable the extension and reload the window. For any other cause, run **Help: Start Extension Bisect** in VS Code.

## What happens when memory is low

1. Claude is about to run a heavy command.
2. If less than 3 GB is available, the check refuses builds, tests, local models and Blender. Below 1.5 GB it also refuses Python scripts. It shows the `borrowram` command to use.
3. Claude runs that command, and your normal permission rules apply to it.
4. Changed files come back. If you edited a file meanwhile, your version stays and the other one is saved as `name.borrowram`.
5. The machine is released. On Kaggle and GitHub the uploaded copy is deleted.

## Settings

<details>
<summary>Every setting and its default</summary>

`~/.config/borrowram.json` is for every folder and `.borrowram.json` is for one repo. Every key is optional.

| Key | Default | Meaning |
|---|---|---|
| `setup` | empty | Command that installs what your project needs |
| `low_memory_mb` | `3000` | Refuse heavy commands below this |
| `very_low_memory_mb` | `1500` | Also refuse Python scripts below this |
| `everywhere` | `false` | Check in every folder |
| `never` | `[]` | Folders whose files are never sent |
| `heavy`, `apps` | common tools | Patterns for commands that count as heavy |
| `max_send_mb` | `200` | Above this, large files are listed and not sent. Add them with `--send` |
| `max_return_mb` | `50` | Bring nothing back if changes are larger than this |
| `timeout_minutes` | `30` | Stop the job after this long |
| `get` | `[]` | GitHub only: ignored files to bring back |
| `runner` | `ubuntu-latest` | GitHub only: machine to use |
| `allow_public` | `false` | GitHub only: allow use in a public repo |
| `kaggle`, `kaggle_push` | the normal commands | Kaggle only: other commands to call |

</details>

## Tested on real machines

<details>
<summary>Ten jobs, with the result and the time of each</summary>

| Job | Where | Result | Total time |
|---|---|---|---|
| Python job with a 12.7 GB peak | Kaggle | Passed | 73 s |
| The same job | Colab | Ran out of memory, with a clear message | 44 s |
| 7 short clips to text | Colab T4 | Passed | 88 s |
| 82 s video to subtitles | Colab T4 | Passed | 66 s |
| Blender render with Cycles | Colab | Passed | 71 s |
| Blender render with Eevee | Colab | Passed, but slow without a GPU | 307 s |
| Lean project | Colab | Passed | 44 s |
| LaTeX essay, including the LaTeX install | Colab | Passed | 206 s |
| 12 GB job in a public repo | GitHub | Passed | 50 s |
| 14 GB job in a private repo | GitHub | Failed, with a clear message | 63 s |

</details>

## Limits

- **Start time.** Every job starts on a clean machine. The quickest took 13 seconds in total. For a short job, your laptop is faster.
- **Linux.** Mac programs do not run there.
- **Free services change.** Colab and Kaggle limit free use and can refuse a machine.
- **One Colab job at a time** for each type of machine. Others wait.
- **Paid Colab accounts.** If your Google account has paid compute units, Colab may use them. borrowram never buys anything.
- **Live output** on Colab only. Kaggle and GitHub show it at the end.
- **It cannot shrink an app that is already open.** `doctor` tells you which one to close.

## Fair use

These machines are free because their owners allow it, so use borrowram for single jobs that your laptop cannot hold.

- **One person, one account.** [Colab forbids](https://research.google.com/colaboratory/faq.html) using several accounts to get around its limits, and Kaggle staff say they [ban for it](https://www.kaggle.com/discussions/product-feedback/505475). borrowram does not rotate accounts.
- **No farms.** Do not use it for mining, web hosting or jobs that run all day.
- **Your account is at stake.** Each service decides what counts as abuse. Read the terms of the service you choose.

## Safety

- It refuses to send files that look like secrets, such as `.env`, private keys and common tokens. This check is simple and can miss things. Use `--never` for private folders.
- If a job is killed halfway, the next `borrowram` command releases the Colab machine and deletes what was left on Kaggle or GitHub.
- It refuses public repos on GitHub unless you allow it, because unsaved work would be visible for a short time.
- Files from the other machine are only written inside the job's own folders.
- GitHub's terms allow Actions for the project in that repo, not as a general free computer. That is why other jobs go to Colab by default.

## Other tools

As of December 2026 we found no other tool that acts by itself when memory is low and also sends the job to a free machine. These do one part, or more than borrowram in another direction:

| Tool | Choose it when |
|---|---|
| [colab-fleet](https://github.com/yazzang-homelab/colab-fleet) | You want your agent to manage a queue of Colab jobs |
| [Crabbox](https://github.com/openclaw/crabbox) | You use many clouds or your own machines |
| [rch](https://github.com/Dicklesworthstone/remote_compilation_helper), [shunt](https://github.com/PVasileff/shunt) | You have your own build workers or SSH hosts |
| [cozempic](https://github.com/Ruya-AI/cozempic) | You want to clean up long Claude chats |
| [claude-ram-guard](https://github.com/waleedrizwan/claude-ram-guard) | You want to pause Claude sessions when memory is critical |

## Tests

```sh
python3 -m unittest
```

## Licence

MIT
