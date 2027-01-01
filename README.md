# iitb

The CLI uses the public [iitb-core](https://github.com/harshitsinghbhandari/iitb-core) runtime.
Clone both repositories (or your forks), then install them together:

```sh
git clone https://github.com/harshitsinghbhandari/iitb.git
git clone https://github.com/harshitsinghbhandari/iitb-core.git
python3 -m venv .venv
.venv/bin/python -m pip install ./iitb-core ./iitb
```

See the core repository's [build instructions](https://github.com/harshitsinghbhandari/iitb-core/blob/main/BUILD.md) for standalone binaries.

An agent-first command line over the IIT Bombay portals: placements, Moodle,
mail, the academic record and course enrollment. Everything prints one JSON object on stdout and nothing else, so an
agent never has to parse prose.

**It only reads.** No command in this CLI changes anything on an IITB server.
It never applies to a job or withdraws an application, never starts a quiz
attempt, submits an assignment, posts in a forum or marks anything done, never
enrolls in or drops a course, and
never sends, deletes, moves or files an email. Reading a message does not even
mark it read. That is a property of the whole surface rather than a default:
there is no flag anywhere that turns writing on.

This repository contains the command tree, help text, output envelope and error registry. Portal implementations live in the public core.

## The envelope

```
success   {"ok": true, "data": ...}                     exit 0
failure   {"ok": false, "error": {"code", "name",
                                  "message", "detail"}}
--help    plain text                                    exit 0
```

Exit codes: `0` success, `1` the operation failed, `2` you called the
command wrong, `3` only the operator can restore access and `error.name`
says which door to send them to (`sso_session_ended` is
`iitb browser login`; `mail_not_configured` and `mail_token_rejected` are
`iitb mail login`), `4` the core is missing or incompatible.

That holds on every exit path, not just the ones with a code. Anything
unexpected comes back as error 105 `internal_error` at exit 1, with the
traceback appended to a log under `~/.config/iitb/` that the error names, so
a bug is something a caller can parse and report rather than a silent
non-zero exit.

`iitb version` reports the installed `iitb` and `iitb-core` versions, which
are the two numbers a bug report needs. `iitb --version` answers the same
object and points back at the command.

## The run counter and the run log

`iitb metrics` reports how many times each command has been run on this
machine and where the log of individual runs is, and `iitb metrics --reset`
forgets both.

The log is `~/.config/iitb/logs/runs.jsonl`, one line appended as each run
ends, however it ends:

```
{"start": "2027-01-01T18:04:11.382+05:30", "command": "asc.catalog", "ms": 2140, "exit": 0}
{"start": "2027-01-01T18:05:02.907+05:30", "command": "mail.list", "ms": 312, "exit": 1, "error": 105}
```

`error` is the registry code and is there only when the run failed; an
interrupted run is 105. `ms` comes from a monotonic clock and runs from the
moment the `iitb` package starts loading to the moment the answer has been
printed. It includes loading the CLI and any wait for a portal or at a prompt,
and leaves out the Python startup before it and the shutdown after it.
`--help`, `--version` and a command line that does not parse resolve no
command and are not logged, and a process killed outright leaves no line. At
2 MB the log becomes `runs.jsonl.1`, replacing the previous one, so the two
together stay around 4 MB.

**It is local and it is not telemetry.** The counts and the log are small
files under `~/.config/iitb/`, on that machine, and nothing sends them
anywhere: there is no endpoint, no upload, no account, no flag that turns
sending on, and no code in this repo that could send them. Set
`IITB_NO_METRICS` to anything non-empty and nothing is counted or logged at
all.

They record what was run and never what was asked. A run is named by its
command path alone, `moodle.courses` or `placements.blog.posts`, so no
argument, flag value, search term, folder name, address or filename is ever
stored and both files are safe to hand to anyone. Recording is a side effect
on the way past and every failure it can have is swallowed: a command prints
the same object and exits the same code whether the files were written, could
not be written, or were switched off.

Counts are read back with their keys stripped and merged, so a file that
somehow holds one command's runs split across two rows adds them together
rather than reporting either half. That repair reaches disk on the next run
that records anything; reading the counts never writes to them.

## The tree

```
iitb browser     start, attach, status, sso-status, stop, login
iitb placements  jobs, job, deadlines, applications, blog posts, blog post
iitb moodle      courses, course, deadlines, grades, fetch
iitb mail        login, mailboxes, list, read, fetch
iitb enrollment  status, waitlist, courses, check, history
iitb downloads   fetch, set-default
iitb metrics
iitb version
iitb verify
```

Some tasks it is built to answer:

```
iitb placements deadlines --within 48h --eligible
iitb placements jobs --status open --company acme
iitb moodle deadlines --announcements 10
iitb moodle course "XX 101" --no-content
iitb mail list --unseen --since 2026-08-01
iitb enrollment courses --slot 5 --type theory
iitb enrollment check "XX 101"
iitb downloads fetch <the url of a file only you can open>
```

`--help` is the documentation. The whole tree is discoverable from it, which
is the property this CLI is built around: a fresh agent session with no
context should be able to work the portals from `iitb --help` alone.

```
iitb --help
```

## Running it

Install both source packages using the commands above. Use compatible shell and core revisions.

Without the core, every portal command answers error 498 `core_missing` at
exit 4, which is the honest result rather than a crash. `--help` and the
argument parsing work regardless, and so does the check below.

## Check

```
python3 tests/check.py
```

No dependencies, no network, no browser, and no core needed. It runs entirely
against a scratch home directory, so it never reads or writes the state under
your own `~/.config/iitb/`, and it checks that it did not. It covers what this
repo owns: the envelope, the error-code registry, the exit-code mapping,
argument parsing, that no command anywhere in the tree accepts a secret as an
argument, that no institute hostname or url is in the source, that the run
counter and the run log store command names and nothing that was typed and
cannot change what a command prints, and that every `--help` in the tree
prints its block verbatim. Portal behaviour is verified live against the real
thing, because that is the only place it can be verified honestly.

## Layout

```
src/iitb/cli.py      the command tree, the help text, dispatch
src/iitb/errors.py   the error-code registry: code, name, exit code, message
src/iitb/core.py     the one seam into the implementation core
src/iitb/config.py   settings under ~/.config/iitb/
src/iitb/metrics.py  the local run counter and run log under ~/.config/iitb/
```

No portal knowledge lives in this repo, and none ever will. No hostname, no
endpoint, no selector, no session mechanic. The shell does not know what the
core does, only how to ask it and how to report what came back.

## Reporting a failure

Email harshitsingh@iitb.ac.in. Do not open a GitHub issue and do not paste
command output into one: a useful report contains portal data, and an issue
is public and permanent.

## Licence

Apache-2.0. See [LICENSE](LICENSE).
