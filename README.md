# borrowram

**Your laptop is out of memory. GitHub has a spare machine.**

Coding agents start builds and tests without checking whether your laptop can hold them. `borrowram` checks first. When memory is low, it stops the heavy command and tells the agent to run it on a GitHub Actions machine instead. The output, the exit code and the changed files come back to your folder.

You need no server, no cloud account and no card. You need a GitHub repo and one Python file with no dependencies.

```console
$ borrowram run -- python3 demo/big_job.py 6
borrowram: sending python3 demo/big_job.py 6 to a GitHub machine
borrowram: in progress (17s)
borrowram: completed (27s)
...
6 GB held
borrowram: exit 0, 3.4s on the machine, 41s in total, largest process 6154 MB, 0 file(s) back
```

## Install

You need Python 3.9 or later, git, and the [GitHub CLI](https://cli.github.com) signed in with `gh auth login`.

```sh
git clone https://github.com/technoob05/borrowram
ln -s "$PWD/borrowram/borrowram.py" ~/.local/bin/borrowram
```

Try it in any repo you can push to:

```sh
borrowram run -- pytest -q
```

To let Claude Code use it when memory is low:

```sh
borrowram install
cd your-repo && borrowram init
```

`install` adds one check to `~/.claude/settings.json` and keeps a copy of the old file. The check does nothing in repos where you have not run `init`.

If you use Claude Code's command sandbox on a Mac, it blocks the GitHub CLI. Add this to `~/.claude/settings.json`, so that only this one command runs outside the sandbox:

```json
"sandbox": { "enabled": true, "excludedCommands": ["borrowram run *"] }
```

## What happens

1. Claude is about to run a heavy command, for example `pytest`.
2. If less than 3 GB is available, the check refuses it and shows the `borrowram run` command to use.
3. Claude runs that command, and your normal permission rules apply to it.
4. Your folder, with unsaved work, goes to a temporary branch. Your own branch and staged files do not change.
5. The job runs. Changed files come back, and the temporary branch is deleted.

If you edited a file while the job was running, your version stays. The other version is saved next to it as `name.borrowram`.

## What is using my memory?

```sh
borrowram doctor
```

It groups memory use by app. The agent is not always the cause. On the laptop this was written for, five Claude processes used 0.5 GB and the extensions of one VS Code window used 4.0 GB.

## Settings

`.borrowram.json` in your repo. Every key is optional.

| Key | Default | Meaning |
|---|---|---|
| `setup` | empty | Command that installs what your project needs |
| `get` | `[]` | Ignored files to bring back, for example `build/*.pdf` |
| `low_memory_mb` | `3000` | The check acts below this much available memory |
| `heavy` | common build and test tools | Patterns for commands that count as heavy |
| `runner` | `ubuntu-latest` | GitHub machine to use |
| `timeout_minutes` | `30` | Stop the job after this long |
| `max_return_mb` | `50` | Bring nothing back if changes are larger than this |
| `allow_public` | `false` | Allow use in a public repo |

## Limits

- **Memory.** GitHub gives 8 GB to private repos and 16 GB to public ones. In our tests on a private repo, a 7 GB job finished and a 14 GB job failed.
- **Start time.** The smallest job took 26 seconds in total. Each job starts on a clean machine and runs `setup` again. For a 10 second test, your laptop is faster.
- **Linux only by default.** Mac programs will not run there.
- **Output comes at the end.** The live log is on the page that `borrowram` prints.
- **Ignored files stay home.** Data that git ignores is not sent.
- **Minutes.** Private repos use your included Actions minutes.

## Safety

- It refuses to send files that look like secrets, such as `.env`, private keys and common tokens. This check is simple and can miss things.
- It refuses public repos unless you allow it, because your unsaved work would be visible for a short time.
- Your repo's other workflows are left out of the temporary branch, so they do not start.
- Local git hooks do not run for the temporary push.

GitHub's terms allow Actions for building and testing the project in that repo. They do not allow it as a general free computer. Use `borrowram` for the repo's own work.

## Other tools

If you have a server or pay for a cloud, these do more:

| Tool | Runs on | Starts by itself when memory is low |
|---|---|---|
| borrowram | GitHub Actions | Yes |
| [Crabbox](https://github.com/openclaw/crabbox) | Many clouds, Codespaces, your own machines | Not described in its README |
| [rch](https://github.com/Dicklesworthstone/remote_compilation_helper) | Your own workers | Sends builds whatever the memory |
| [shunt](https://github.com/PVasileff/shunt) | Your own SSH hosts | Sends every command after you switch |

## Tests

```sh
python3 -m unittest
```

## Licence

MIT
