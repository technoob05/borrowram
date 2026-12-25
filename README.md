# borrowram

**Your laptop is out of memory. Free machines are not.**

Coding agents start builds, renders and transcriptions without checking whether your laptop can hold them. `borrowram` checks first. When memory is low, it stops the heavy command and tells the agent to run it on a free Colab, Kaggle or GitHub machine. The output, the exit code and the changed files come back to your folder.

It is one Python file with no dependencies. You need no server and no card.

```console
$ borrowram run --on kaggle -- python3 frames.py
borrowram: sending 3 file(s), 1.1 MB to a Kaggle machine (31 GB memory, account me)
borrowram: complete (54s)
(2400, 720, 1280, 3) 6.2 GB of frames
borrowram: exit 0, 22.8s on the machine, 73s in total, largest process 12717 MB, 1 file(s) back
```

## Which machine

| | Memory | GPU | Good for | Sign in with |
|---|---|---|---|---|
| Colab (default) | 12 GB | T4 with `--gpu` | Scripts, renders, transcription | `colab` command line tool |
| Kaggle | 31 GB | Not used here | The largest jobs | `kaggle` command line tool |
| GitHub Actions | 8 GB private, 16 GB public | No | The repo's own builds and tests | `gh auth login` |

Choose with `--on colab`, `--on kaggle` or `--on github`. Without `--on`, builds and tests in a repo with a `.borrowram.json` file go to GitHub and everything else goes to Colab.

## Install

You need Python 3.9 or later, git, and at least one of the three tools in the table above.

```sh
git clone https://github.com/technoob05/borrowram
ln -s "$PWD/borrowram/borrowram.py" ~/.local/bin/borrowram
uv tool install google-colab-cli
```

To let Claude Code use it whenever memory is low:

```sh
borrowram install --sandbox
borrowram init --everywhere --never ~/private-folder
```

`install` adds one check to `~/.claude/settings.json` and keeps a copy of the old file. `--sandbox` lets only `borrowram run` and `borrowram transcribe` work outside Claude's command sandbox, which otherwise blocks the sign-in tools on a Mac. Files in a `--never` folder are never sent. To turn the check on for one repo only, run `borrowram init` there instead.

## Commands

```sh
borrowram run -- python3 heavy.py
borrowram run --gpu -- python3 train.py
borrowram transcribe talk.mp4 --format srt
borrowram slim CHAT_ID
borrowram doctor
```

**run** keeps the same folder paths on the other machine. It sends your folder, the files your command names, and the files your scripts name or import. Lean, LaTeX and Blender are installed there when the command needs them.

**transcribe** runs Whisper large v3 turbo on a free GPU, so no model is loaded on your laptop. It writes the text next to each file.

**slim** makes a small copy of a long Claude Code chat. See the next section.

**doctor** groups memory use by app and lists long chats that are open.

## When VS Code is the problem

Claude Code in VS Code loads the whole chat file into memory for each open tab. `/compact` does not make that file smaller ([issue 97230](https://github.com/anthropics/claude-code/issues/97230)). We measured about 1.2 to 1.3 MB of memory for each MB of chat, for each load.

`slim` copies the part after the last `/compact`, plus the messages Claude kept. In our test the copy gave Claude the same number of message tokens as the original, 62.8k. The old chat is not changed. You cannot scroll back to earlier messages in the copy, so keep the old file.

## What happens when memory is low

1. Claude is about to run a heavy command.
2. If less than 3 GB is available, the check refuses builds, tests, local models and Blender. Below 1.5 GB it also refuses Python scripts. It shows the `borrowram` command to use.
3. Claude runs that command, and your normal permission rules apply to it.
4. Changed files come back. If you edited a file meanwhile, your version stays and the other one is saved as `name.borrowram`.
5. The machine is released. On Kaggle and GitHub the uploaded copy is deleted.

## Settings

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

## Tested on real machines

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

## Limits

- **Start time.** Every job starts on a clean machine. The quickest took 13 seconds in total. For a short job, your laptop is faster.
- **Linux.** Mac programs do not run there.
- **Free services change.** Colab and Kaggle limit free use and can refuse a machine.
- **One Colab job at a time** for each type of machine. Others wait.
- **Live output** on Colab only. Kaggle and GitHub show it at the end.
- **It cannot shrink an app that is already open.** `doctor` tells you which one to close.

## Safety

- It refuses to send files that look like secrets, such as `.env`, private keys and common tokens. This check is simple and can miss things. Use `--never` for private folders.
- It refuses public repos on GitHub unless you allow it, because unsaved work would be visible for a short time.
- Files from the other machine are only written inside the job's own folders.
- GitHub's terms allow Actions for the project in that repo, not as a general free computer. That is why other jobs go to Colab or Kaggle.

## Other tools

If you have a server or pay for a cloud, these do more: [Crabbox](https://github.com/openclaw/crabbox) (many clouds and your own machines), [rch](https://github.com/Dicklesworthstone/remote_compilation_helper) (builds on your own workers) and [shunt](https://github.com/PVasileff/shunt) (your own SSH hosts).

## Tests

```sh
python3 -m unittest
```

## Licence

MIT
