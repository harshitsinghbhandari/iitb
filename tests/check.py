#!/usr/bin/env python3
"""The shell's own check: envelope, exit codes, error mapping, parsing.

Runnable with nothing installed and nothing live::

    python3 tests/check.py

It covers exactly the logic this repo owns and no more. There is no portal
here, no fixture, no recorded response, and no fake core beyond an object
that raises: a check that pretended to know what the core returns would be
asserting the contract against itself. The portal behaviour is verified live
against the real thing, which is the only place it can be verified honestly.
"""

from __future__ import annotations

import atexit
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from iitb import cli, core, metrics  # noqa: E402
from iitb.errors import REGISTRY, CliError  # noqa: E402

failures: list[str] = []

# --- this check runs against a scratch home, all of it -----------------------
# Every command dispatched below writes a run count, so a check that ran
# against the ambient home would count its own thirty-odd dispatches into the
# operator's real ~/.config/iitb/, and a run of it under a deliberately broken
# build would leave that damage behind in a file nobody thinks of as test
# output. It has happened, which is why this is here.
#
# Redirected once, before the first dispatch, rather than section by section.
# A redirect that each section has to remember is one a later section will
# forget, and the way that failure announces itself is a wrong number in
# somebody's real state directory rather than a failing check. The sections
# below that set the home for their own reasons still work: they save and restore
# whatever they found, which is now this scratch directory.
#
# ~/.config/iitb/ is derived from the home directory and from nothing else, so
# moving the home directory moves all of it: the settings, the error log, and
# the counter.
_scratch = tempfile.TemporaryDirectory()
atexit.register(_scratch.cleanup)
HOME_ENV = "USERPROFILE" if os.name == "nt" else "HOME"
REAL_HOME = os.environ.get(HOME_ENV)
os.environ[HOME_ENV] = _scratch.name


# Exactly the files this repo's own code writes, and no others. The state
# directory also holds things the shell never touches, and one of them is a
# browser profile that rewrites its own caches while it runs, so fingerprinting
# the directory whole would fail this check whenever the operator happened to
# have a browser up. Naming the files keeps the guard about what the
# shell did rather than about what else was happening on the machine.
SHELL_WRITES = (
    "metrics.json", "config.json", "logs/internal-error.log",
    "logs/runs.jsonl", "logs/runs.jsonl.1",
)


def real_state() -> tuple | None:
    """A fingerprint of the files this repo writes under the operator's home.

    Taken before anything runs and again at the end. The property it pins is
    the one the redirect above exists for, and it is worth pinning separately
    because the redirect is a single line that a later edit could move, drop,
    or run after the first dispatch without anything else noticing.
    """
    if not REAL_HOME:
        return None
    directory = Path(REAL_HOME) / ".config" / "iitb"
    fingerprint = []
    for name in SHELL_WRITES:
        item = directory / name
        try:
            fingerprint.append((name, item.read_bytes()))
        except OSError:  # not there, which is itself a state worth pinning
            fingerprint.append((name, None))
    return tuple(fingerprint)


UNTOUCHED = real_state()


def check(condition, label):
    if not condition:
        failures.append(label)


def run(*argv):
    """Run the CLI in-process. Returns (exit code, parsed stdout or text)."""
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(list(argv))
    text = out.getvalue()
    try:
        return code, json.loads(text)
    except ValueError:
        return code, text


def fails_with(argv, code):
    status, body = run(*argv)
    name, exit_code, message = REGISTRY[code]
    check(isinstance(body, dict), f"{argv}: stdout is not JSON")
    check(body.get("ok") is False, f"{argv}: envelope is not a failure")
    error = body.get("error", {})
    check(error.get("code") == code, f"{argv}: code {error.get('code')} != {code}")
    check(error.get("name") == name, f"{argv}: name {error.get('name')} != {name}")
    check(error.get("message") == message, f"{argv}: message is not the registry's")
    check(status == exit_code, f"{argv}: exit {status} != {exit_code}")


# --- the registry is internally consistent ----------------------------------

seen_names = set()
for code, (name, exit_code, message) in REGISTRY.items():
    check(100 <= code <= 999, f"code {code} is not 3 digits")
    check(exit_code in (0, 1, 2, 3, 4), f"code {code} has exit {exit_code}")
    check(name not in seen_names, f"name {name} is used twice")
    seen_names.add(name)
    check(bool(message.strip()), f"code {code} has no message")
    # Usage errors are the 2xx block and nothing else is, in both directions.
    check(
        (exit_code == 2) == (200 <= code < 300),
        f"code {code} exits {exit_code}, which does not match the 2xx block",
    )

# Exit 3 means one thing across the whole surface: go and get the operator.
# Five codes now say it, and each one has to name the command that fixes it,
# because they do not have the same remedy. A mail failure that sent someone to
# `iitb browser login` would be a remedy that cannot work, told confidently.
exit_three = sorted(code for code, row in REGISTRY.items() if row[1] == 3)
expected_exit_three = [103, 150, 151, 300, 310]
check(exit_three == expected_exit_three,
      f"exit 3 is {exit_three}, expected {expected_exit_three}")
check(REGISTRY[103][0] == "sso_session_ended", "103 is not sso_session_ended")
check("iitb browser login" in REGISTRY[103][2], "103 does not name its remedy")
for code in (150, 151):
    check("iitb mail login" in REGISTRY[code][2], f"{code} does not name its remedy")
    check(
        "iitb browser login" not in REGISTRY[code][2],
        f"{code} sends the operator to the browser, which cannot fix mail",
    )
for code, name in ((300, "asc_login_needed"), (310, "asc_login_failed")):
    check(REGISTRY[code][0] == name, f"{code} is not {name}")
    check("iitb asc login" in REGISTRY[code][2], f"{code} does not name its remedy")
check("`iitb browser login` is a different system" in REGISTRY[300][2],
      "300 does not warn against the wrong login")
check("iitb browser login" not in REGISTRY[310][2],
      "310 sends the operator to the wrong login")
check(REGISTRY[104][1] == 1, "104 browser_unavailable must be exit 1, not exit 3")

# 104 and 171 are two conditions with two remedies, and folding them back into
# one would cost a new operator the only sentence that unblocks them. 171 has
# to keep saying how to install Chrome; 104 has to keep not saying it, because
# a Chrome that will not start is not a Chrome that is missing.
check(REGISTRY[171][0] == "chrome_not_found", "171 is not chrome_not_found")
check(REGISTRY[171][1] == 1, "171 chrome_not_found must be exit 1, not exit 3")
check(
    "google.com/chrome" in REGISTRY[171][2],
    "171 does not tell the operator where to get Chrome",
)
check(
    "IITB_CHROME_BIN" in REGISTRY[171][2],
    "171 does not name the override for a Chrome installed elsewhere",
)
check(
    "install" not in REGISTRY[104][2].lower(),
    "104 tells the operator to install Chrome, which is 171's job",
)
check(REGISTRY[497][1] == 4, "497 core_incompatible must be exit 4")
check(REGISTRY[498][1] == 4, "498 core_missing must be exit 4")
check(REGISTRY[499][1] == 1, "499 core_failed must be exit 1")

# The moodle block. Every one of them is operational: the surface adds no exit
# 3 and no usage code of its own, which is the property the block was designed
# around and the one a later edit is most likely to break by promoting a
# session failure to exit 3.
for code in range(140, 150):
    check(code in REGISTRY, f"moodle code {code} is missing from the registry")
    check(REGISTRY[code][1] == 1, f"moodle code {code} is not exit 1")
check(
    not any(240 <= code < 270 for code in REGISTRY),
    "240-269 is reserved for moodle usage and was ruled deliberately empty",
)

# The mail block. 150 and 151 are the two exit 3s, checked above; the other six
# are operational and must stay that way. Promoting one of them to exit 3 would
# send the operator to type a token at a problem a token cannot fix, and
# demoting 150 or 151 would leave an agent looping on a credential only a human
# can replace.
for code in range(150, 158):
    check(code in REGISTRY, f"mail code {code} is missing from the registry")
for code in range(152, 158):
    check(REGISTRY[code][1] == 1, f"mail code {code} is not exit 1")
check(
    not any(270 <= code < 290 for code in REGISTRY),
    "270-289 is reserved for mail usage and was ruled deliberately empty",
)

# The rest of the 190 block, which two features reached at once. Metrics took
# 192 first and keeps it; downloads moved up to 193, 194 and 195. Both halves
# are pinned by name here, because the failure this guards against is silent:
# the core carries these numbers on its exception classes and the shell trusts
# them, so a downloads code sitting on 192 would report an unreachable file
# service to the operator as "the usage counts could not be cleared".
check(REGISTRY[192][0] == "metrics_unwritable", "192 is not metrics_unwritable")
DOWNLOAD_CODES = {
    193: "download_source_unreachable",
    194: "download_not_found",
    195: "download_session_recovery_failed",
}
for code, name in DOWNLOAD_CODES.items():
    check(code in REGISTRY, f"download code {code} is missing from the registry")
    check(REGISTRY[code][0] == name, f"{code} is not {name}")
    # All three are exit 1. 194 in particular must never become exit 3: a dead
    # link is not something signing in again would fix, and sending the operator
    # to sign in for one wastes their time and leaves the link exactly as dead.
    check(REGISTRY[code][1] == 1, f"download code {code} is not exit 1")
check(
    "iitb downloads --help" in REGISTRY[195][2],
    "195 does not say where to report it",
)

# --- core exception names map to codes without importing the core -----------

for class_name, expected in [
    ("ASCPageRedirected", 313),
    ("EnrollmentSessionRecoveryFailed", 350),
    ("EnrollmentUnreachable", 351),
    ("EnrollmentHTTPError", 352),
    ("EnrollmentResponseUnexpected", 353),
    ("EnrollmentCourseNotFound", 354),
    ("BrowserUnavailable", 104),
    ("SSOCheckFailed", 170),
    # A subclass of BrowserUnavailable in the core, and still its own code
    # here: the shell reads the class name, so the narrower answer survives
    # the hierarchy.
    ("ChromeNotFound", 171),
    ("SSOSessionEnded", 103),
    ("PortalUnreachable", 110),
    ("PortalResponseUnexpected", 112),
    ("JobNotFound", 114),
    ("DownloadTargetExists", 124),
    ("CourseNotFound", 140),
    ("CourseAmbiguous", 141),
    ("MoodleUnreachable", 142),
    # The acronym case, which the naive slug rule gets wrong: this must not
    # come out as moodle_h_t_t_p_error and fall through to 499.
    ("MoodleHTTPError", 143),
    ("MoodleResponseUnexpected", 144),
    ("MoodleSessionRecoveryFailed", 145),
    ("CourseStructureUnavailable", 146),
    ("ActivityNotFound", 147),
    ("ActivityHasNoFile", 148),
    ("GradeReportUnavailable", 149),
    ("MailNotConfigured", 150),
    ("MailTokenRejected", 151),
    ("MailUnreachable", 152),
    ("MailProtocolError", 153),
    # The other acronym-adjacent case: this must not come out as
    # mail_box_not_found, which is in the registry under no code at all.
    ("MailboxNotFound", 154),
    ("MessageNotFound", 155),
    ("MessageUnreadable", 156),
    ("MessageHasNoAttachments", 157),
    ("ConfigUnwritable", 191),
    ("DownloadSourceUnreachable", 193),
    ("DownloadNotFound", 194),
    ("DownloadSessionRecoveryFailed", 195),
    ("ValueError", 499),
    ("SomethingNobodyNamedYet", 499),
]:
    exc = type(class_name, (Exception,), {})()
    got = core.code_for(exc)
    check(got == expected, f"{class_name} mapped to {got}, expected {expected}")

# An explicit code attribute wins over the name, and a nonsense one does not.
tagged = type("Whatever", (Exception,), {})()
tagged.code = 113
check(core.code_for(tagged) == 113, "an explicit .code should win")
tagged.code = 777
check(core.code_for(tagged) == 499, "an unregistered .code should fall back to 499")

# --- usage errors are the envelope, not argparse's stderr -------------------

fails_with([], 200)
fails_with(["nonsense"], 200)
fails_with(["placements"], 200)
fails_with(["placements", "nonsense"], 200)
fails_with(["placements", "job"], 201)
fails_with(["placements", "job", "not-a-number"], 202)
# A posting is named by id, or by company and job code together. Half of the
# pair is 201 and both routes at once is 204, and neither reaches the core.
fails_with(["placements", "job", "--job-code", "7"], 201)
fails_with(["placements", "job", "--company", "acme"], 201)
fails_with(["placements", "job", "12", "--job-code", "7"], 204)
fails_with(["placements", "job", "12", "--company", "acme"], 204)
fails_with(["placements", "job", "12", "--company", "acme", "--job-code", "7"], 204)
fails_with(["placements", "jobs", "--status", "sideways"], 202)
fails_with(["placements", "deadlines", "--within", "soon"], 202)
fails_with(["placements", "blog", "posts", "--since", "yesterday"], 202)
fails_with(["placements", "blog", "posts", "--page", "0"], 202)
fails_with(["placements", "blog", "post", "12", "--blog", "alumni"], 202)

# moodle. A course is a string on purpose, so "not a number" is not a usage
# error here: the positional takes an id or a code and only the live enrolment
# can tell which. What is a usage error is a missing course, a type that is not
# a type, a count that is not a count, and the one pair of flags that has no
# reading. None of these may reach the core.
fails_with(["moodle"], 200)
fails_with(["moodle", "nonsense"], 200)
fails_with(["moodle", "course"], 201)
fails_with(["moodle", "course", "XX 101", "--include", "nope"], 202)
# "unmapped" is a result, not a request, so it is not includable either.
fails_with(["moodle", "course", "XX 101", "--include", "file,unmapped"], 202)
fails_with(["moodle", "course", "XX 101", "--include", ""], 202)
fails_with(["moodle", "course", "XX 101", "--no-content", "--include", "file"], 204)
fails_with(["moodle", "deadlines", "--announcements", "five"], 202)
fails_with(["moodle", "deadlines", "--announcements", "-1"], 202)
fails_with(["moodle", "deadlines", "--since", "yesterday"], 202)
fails_with(["moodle", "fetch"], 201)
fails_with(["moodle", "fetch", "not-an-id-or-a-url"], 202)

# mail. A mailbox is a string for the same reason a course is: folder names are
# the operator's own. A UID is not: it is a number or it is nothing.
fails_with(["mail"], 200)
fails_with(["mail", "nonsense"], 200)
fails_with(["mail", "read"], 201)
fails_with(["mail", "read", "not-a-uid"], 202)
fails_with(["mail", "fetch"], 201)
fails_with(["mail", "fetch", "not-a-uid"], 202)
fails_with(["mail", "list", "--limit", "0"], 202)
fails_with(["mail", "list", "--limit", "all"], 202)
fails_with(["mail", "list", "--since", "yesterday"], 202)
fails_with(["mail", "list", "--mailbox"], 201)
# The one that matters most: there is no way to hand this tree a token on the
# command line, so asking to is a usage error rather than a disclosure.
fails_with(["mail", "login", "--token", "hunter2"], 202)
fails_with(["mail", "login", "--password", "hunter2"], 202)

# downloads fetch. A url is a string beyond being url-shaped, because which
# services this CLI downloads from is the core's knowledge and a host list in
# this repo would publish it. What the shell can reject is a value that is not a
# url at all, and a missing one.
fails_with(["downloads"], 200)
fails_with(["downloads", "nonsense"], 200)
fails_with(["downloads", "fetch"], 201)
fails_with(["downloads", "fetch", "not-a-url"], 202)
fails_with(["downloads", "fetch", "   "], 202)

# The defaults the help blocks state, held to the blocks rather than to the
# core: a block that says "Default: INBOX" over a parser that says something
# else is a lie this repo shipped.
parsed = cli.build_parser().parse_args(["mail", "list"])
check(
    (parsed.mailbox, parsed.limit) == (cli.DEFAULT_MAILBOX, cli.DEFAULT_LIMIT),
    f"mail list defaulted to {parsed.mailbox!r}/{parsed.limit}",
)
check(f"Default: {cli.DEFAULT_MAILBOX}." in cli.MAIL_LIST_HELP,
      "the list help does not state the mailbox default the parser uses")
check(f"Default: {cli.DEFAULT_LIMIT}." in cli.MAIL_LIST_HELP,
      "the list help does not state the limit default the parser uses")
for block in (cli.MAIL_READ_HELP, cli.MAIL_FETCH_HELP):
    check(f"Default: {cli.DEFAULT_MAILBOX}." in block,
          "a mail help block does not state the mailbox default")
# `--from` is the operator's spelling and `from` is a Python keyword, so the
# destination is renamed. A rename that got lost would silently drop the filter.
parsed = cli.build_parser().parse_args(
    ["mail", "list", "--from", "someone", "--search", "a phrase", "--unseen"]
)
check(
    (parsed.sender, parsed.search, parsed.unseen) == ("someone", "a phrase", True),
    "--from/--search/--unseen did not survive the parse",
)
parsed = cli.build_parser().parse_args(["mail", "read", "7", "--mailbox", "Sent"])
check((parsed.uid, parsed.mailbox) == (7, "Sent"), "mail read did not parse its pair")

# The values that must survive the parse rather than being rejected by it.
parsed = cli.build_parser().parse_args(
    ["moodle", "deadlines", "XX 101", "--announcements", "0"]
)
check(parsed.announcements == 0, "--announcements 0 did not survive the parse")
check(parsed.course == "XX 101", "a course with a space did not survive the parse")
parsed = cli.build_parser().parse_args(["moodle", "deadlines"])
check(
    parsed.announcements == cli.DEFAULT_ANNOUNCEMENTS and parsed.course is None,
    "deadlines with no argument did not default to every course at the default depth",
)
check(
    cli.include_types(" file , assignment ") == ["file", "assignment"],
    "--include did not split on commas and strip whitespace",
)
check(
    "unmapped" not in cli.INCLUDE_CHOICES,
    "unmapped is a result, not a type --include may ask for",
)

# --- browser login: the seam it calls, and the two answers it maps ---------
# The command blocks on a human, so the half this repo owns is the wiring on
# either side of that wait: it calls one core seam with no arguments, a session
# comes back as a success carrying the user, and a sign-in that never happened
# is exit 3 with 103, the same code every other surface uses for "go and get
# the operator". The core is replaced here, so nothing opens a window and
# nothing waits five minutes for one.

answer: dict = {}
reached = []
canonical_call = core.call
try:
    core.call = lambda *a, **k: reached.append((a, k)) or answer

    answer = {"logged_in": True, "user": "someone", "detail": "live"}
    status, body = run("browser", "login")
    check(status == 0, f"browser login: exit {status} != 0")
    check(
        reached == [((cli.BROWSER, "login"), {})],
        f"browser login called {reached}, not the login seam with no arguments",
    )
    check(
        body.get("data") == {"loggedIn": True, "user": "someone"},
        f"browser login returned {body.get('data')}, not the session and its user",
    )

    # Not signed in is not a truthful exit 0 with a false field: an agent must
    # never have to read a field to find out that it needs a human.
    answer = {"logged_in": False, "user": None, "detail": "the window was closed"}
    fails_with(["browser", "login"], 103)
    status, body = run("browser", "login")
    check(
        body.get("error", {}).get("detail") == "the window was closed",
        "browser login dropped the core's runtime detail",
    )
finally:
    core.call = canonical_call

# --- mail login: the prompt, and the promise that the token is never argv ----
# The security property of this whole surface is one sentence: a token reaches
# this CLI through a hidden prompt and through nothing else. It is checked from
# both directions, because each half fails silently on its own. First that no
# argument anywhere in the tree could carry a secret, walking the built parser
# rather than trusting the list of flags written above. Then that the handler
# really does read one with getpass, really does pass it to the core, and never
# lets it out through stdout.

def options(parser, path=()):
    """Every option string and metavar in the tree, with where it was found."""
    for action in parser._actions:
        names = list(action.option_strings) or [str(action.dest)]
        for name in names:
            yield " ".join(path), name
        if hasattr(action, "_name_parser_map"):
            for name, child in action._name_parser_map.items():
                yield from options(child, path + (name,))


SECRETS = ("token", "password", "passwd", "secret", "credential", "auth")
for where, name in options(cli.build_parser()):
    lowered = name.lower().lstrip("-")
    check(
        not any(word in lowered for word in SECRETS),
        f"`iitb {where}` takes an argument named {name!r}: a secret must never "
        "be argv, where every process on the machine can read it and the "
        "shell's history file keeps it",
    )

asked: list = []
answer = {}
reached = []
noise = io.StringIO()  # the prompts and the warning, which belong on stderr
canonical_call = core.call
canonical_getpass = cli.getpass.getpass
canonical_ask = cli.ask
canonical_stderr = sys.stderr
try:
    sys.stderr = noise
    def fake_call(module, function, **kwargs):
        reached.append((module, function, kwargs))
        if function == "configured":
            return {"configured": False, "credentialPath": "/nowhere", "permissions": None}
        return answer

    def fake_getpass(prompt="", stream=None):
        asked.append(("getpass", prompt, stream))
        return "  s3cret-token\n"

    core.call = fake_call
    cli.getpass.getpass = fake_getpass
    cli.ask = lambda prompt: asked.append(("visible", prompt, None)) or "someone"

    answer = {"ldapId": "someone", "credentialPath": "/tmp/x", "mailboxCount": 6}
    status, body = run("mail", "login")
    check(status == 0, f"mail login: exit {status} != 0")
    check(body.get("data") == answer, "mail login did not return the core's receipt")
    check(
        [(module, function) for module, function, _ in reached]
        == [(cli.MAIL, "configured"), (cli.MAIL, "login")],
        f"mail login called {[r[:2] for r in reached]}, not configured then login",
    )
    check(
        reached[-1][2] == {"ldap_id": "someone", "token": "  s3cret-token\n"},
        "mail login did not hand the core exactly what it collected",
    )
    # Not stripped, not normalised, not inspected here: what to do with
    # surrounding whitespace on a pasted token is the core's call, and it makes
    # it. A shell that trimmed it would be a second opinion about a secret.
    check(
        [kind for kind, _, _ in asked] == ["visible", "getpass"],
        f"mail login prompted {[k for k, _, _ in asked]}, not visibly then hidden",
    )
    check(
        asked[1][2] is noise,
        "the hidden prompt does not fall back to stderr, so on a terminal-less "
        "run it could echo into stdout",
    )
    check("s3cret-token" not in json.dumps(body), "the token reached stdout")

    # An ldap id on the command line is a convenience and skips one prompt. The
    # token prompt is not skippable, which is the point.
    asked.clear()
    reached.clear()
    run("mail", "login", "someone")
    check(
        [kind for kind, _, _ in asked] == ["getpass"],
        "an ldap id on the command line did not skip its own prompt, or skipped "
        "the token prompt, which must never be skippable",
    )

    # Ctrl-C or a closed pipe at either prompt: nothing was collected, so
    # nothing is sent and nothing is stored. 201, not a traceback and not 105.
    for interruption in (EOFError(), KeyboardInterrupt()):
        for at in ("visible", "getpass"):
            reached.clear()
            def refuse(*a, **k):
                raise interruption

            cli.ask = refuse if at == "visible" else (lambda prompt: "someone")
            cli.getpass.getpass = refuse if at == "getpass" else fake_getpass
            fails_with(["mail", "login"], 201)
            check(
                [f for _, f, _ in reached] == ["configured"],
                f"a {type(interruption).__name__} at the {at} prompt still "
                f"called {[f for _, f, _ in reached]}",
            )
finally:
    core.call = canonical_call
    cli.getpass.getpass = canonical_getpass
    cli.ask = canonical_ask
    sys.stderr = canonical_stderr

# Whatever went to stderr along the way, the token is not in it. The warning
# and the prompts are written by this repo, so this is a check on strings this
# repo authors rather than on the core.
check("s3cret-token" not in noise.getvalue(), "the token was echoed to stderr")
check(
    "never printed, logged, or returned" in noise.getvalue(),
    "mail login did not warn the operator before asking for a token",
)

# `ask` prompts on stderr, never on stdout: one JSON object per invocation is
# the contract, and a prompt printed into the middle of it breaks the parse.
prompted = io.StringIO()
canonical_stderr, canonical_stdin = sys.stderr, sys.stdin
try:
    sys.stderr = prompted
    sys.stdin = io.StringIO("  someone \n")
    out = io.StringIO()
    with redirect_stdout(out):
        got = cli.ask("IITB LDAP id: ")
    check(got == "someone", f"ask returned {got!r}, not the stripped line")
    check(out.getvalue() == "", "ask wrote its prompt to stdout")
    check("IITB LDAP id: " in prompted.getvalue(), "ask did not prompt on stderr")

    sys.stdin = io.StringIO("")
    try:
        cli.ask("x")
        check(False, "ask on a closed stdin did not raise")
    except EOFError:
        pass
finally:
    sys.stderr, sys.stdin = canonical_stderr, canonical_stdin

# The public message is where the operator is told what to run, so the command
# name has to be in it: a 103 that does not name `iitb browser login` leaves an
# agent to invent the remedy.
check(
    "iitb browser login" in REGISTRY[103][2],
    "the 103 message does not name `iitb browser login`",
)
check(
    "iitb browser login" in cli.ROOT_HELP,
    "the root help does not name `iitb browser login`",
)
# The one prerequisite this CLI cannot install for itself, so the browser help
# has to say it before the operator hits it as an error.
check(
    "google.com/chrome" in cli.BROWSER_HELP,
    "the browser help does not say where to get Google Chrome",
)

# --- --help is text on stdout at exit 0, and it is the verbatim block -------

for argv, block in [
    ([], cli.ROOT_HELP),
    (["browser"], cli.BROWSER_HELP),
    (["browser", "login"], cli.BROWSER_LOGIN_HELP),
    (["browser", "sso-status"], cli.BROWSER_SSO_STATUS_HELP),
    (["downloads"], cli.DOWNLOADS_HELP),
    (["downloads", "fetch"], cli.DOWNLOADS_FETCH_HELP),
    (["downloads", "set-default"], cli.DOWNLOADS_SET_DEFAULT_HELP),
    (["placements"], cli.PLACEMENTS_HELP),
    (["placements", "jobs"], cli.PLACEMENTS_JOBS_HELP),
    (["placements", "job"], cli.PLACEMENTS_JOB_HELP),
    (["placements", "deadlines"], cli.PLACEMENTS_DEADLINES_HELP),
    (["placements", "applications"], cli.PLACEMENTS_APPLICATIONS_HELP),
    (["placements", "blog"], cli.PLACEMENTS_BLOG_HELP),
    (["placements", "blog", "posts"], cli.PLACEMENTS_BLOG_POSTS_HELP),
    (["placements", "blog", "post"], cli.PLACEMENTS_BLOG_POST_HELP),
    (["moodle"], cli.MOODLE_HELP),
    (["moodle", "courses"], cli.MOODLE_COURSES_HELP),
    (["moodle", "course"], cli.MOODLE_COURSE_HELP),
    (["moodle", "deadlines"], cli.MOODLE_DEADLINES_HELP),
    (["moodle", "grades"], cli.MOODLE_GRADES_HELP),
    (["moodle", "fetch"], cli.MOODLE_FETCH_HELP),
    (["mail"], cli.MAIL_HELP),
    (["mail", "login"], cli.MAIL_LOGIN_HELP),
    (["mail", "mailboxes"], cli.MAIL_MAILBOXES_HELP),
    (["mail", "list"], cli.MAIL_LIST_HELP),
    (["mail", "read"], cli.MAIL_READ_HELP),
    (["mail", "fetch"], cli.MAIL_FETCH_HELP),
    (["metrics"], cli.METRICS_HELP),
    (["version"], cli.VERSION_HELP),
    (["verify"], cli.VERIFY_HELP),
]:
    label = " ".join(["iitb"] + argv + ["--help"])
    status, text = run(*argv, "--help")
    check(status == 0, f"{label}: exit {status} != 0")
    check(isinstance(text, str), f"{label}: printed JSON, not text")
    check(text.strip() == block.strip(), f"{label}: is not the verbatim block")

# Every leaf in the tree has help. Walk it rather than trusting the list above.
def leaves(parser, path=()):
    actions = [a for a in parser._actions if hasattr(a, "choices") and a.choices]
    subparsers = [a for a in actions if hasattr(a, "_name_parser_map")]
    if not subparsers:
        yield path
        return
    for name, child in subparsers[0]._name_parser_map.items():
        yield from leaves(child, path + (name,))


tree = list(leaves(cli.build_parser()))
check(len(tree) == 48, f"the tree has {len(tree)} leaves, expected 48")
for path in tree:
    status, text = run(*path, "--help")
    check(status == 0, f"iitb {' '.join(path)} --help: exit {status} != 0")
    check(len(str(text)) > 120, f"iitb {' '.join(path)} --help: help is too thin")

# --- a missing core is exit 4, and a missing placements core is too ---------

sys.modules["iitb_core"] = None  # type: ignore[assignment]
sys.modules["iitb_core.placements"] = None  # type: ignore[assignment]
sys.modules["iitb_core.moodle"] = None  # type: ignore[assignment]
sys.modules["iitb_core.mail"] = None  # type: ignore[assignment]
sys.modules["iitb_core.downloads"] = None  # type: ignore[assignment]
fails_with(["placements", "applications"], 498)
fails_with(["browser", "status"], 498)
fails_with(["moodle", "courses"], 498)
fails_with(["mail", "mailboxes"], 498)
# An install problem is reported before a human is asked for anything: a
# `mail login` that prompted for a token and then said "iitb-core is missing"
# would have taken the operator's time for nothing, and taken a secret while
# there was nothing to give it to.
fails_with(["mail", "login"], 498)
del sys.modules["iitb_core"], sys.modules["iitb_core.placements"]
del sys.modules["iitb_core.moodle"], sys.modules["iitb_core.mail"]
del sys.modules["iitb_core.downloads"]

# --- the handshake: one integer, matched exactly, before any seam runs ------
# The core here is a bare module carrying only API_VERSION, which is the
# whole point: the handshake must decide from that number alone, before any
# seam is looked up. Three ways to mismatch, and the detail names the side
# to update in each, because "update something" is the entire value 497 adds
# over 498. The direction matters: sending someone to re-download a gated
# core binary when the fix is `pip install -U iitb` costs them the pipeline
# for nothing.

canonical_compatible = core._compatible
try:
    for api, side in [
        (core.EXPECTED_CORE_API - 1, "iitb-core"),  # older core
        (core.EXPECTED_CORE_API + 1, "iitb"),       # newer core: the shell is old
        (None, "iitb-core"),                        # from before the handshake
    ]:
        core._compatible = False
        fake = types.ModuleType("iitb_core")
        if api is not None:
            fake.API_VERSION = api
        sys.modules["iitb_core"] = fake
        fails_with(["browser", "status"], 497)
        status, body = run("browser", "status")
        detail = body.get("error", {}).get("detail", "")
        check(
            detail.endswith(f"update {side}"),
            f"handshake with core API {api}: detail {detail!r} does not end "
            f"with the remedy `update {side}`",
        )

    # A matching core passes, and what fails after that is its own failure:
    # an absent submodule is still 498, not dressed up as incompatibility.
    core._compatible = False
    fake = types.ModuleType("iitb_core")
    fake.API_VERSION = core.EXPECTED_CORE_API
    sys.modules["iitb_core"] = fake
    sys.modules["iitb_core.browser"] = None  # type: ignore[assignment]
    fails_with(["browser", "status"], 498)

    # A core that fits but predates one seam is 497 per call, and the detail
    # names both the seam and the side to update.
    sys.modules["iitb_core.moodle"] = types.ModuleType("iitb_core.moodle")
    fails_with(["moodle", "courses"], 497)
    status, body = run("moodle", "courses")
    check(status == 4, f"a core without the moodle seam exited {status}, not 4")
    detail = body.get("error", {}).get("detail", "")
    check(
        "iitb_core.moodle.courses" in detail and detail.endswith("update iitb-core"),
        f"a missing seam function reported {detail!r}",
    )
finally:
    core._compatible = canonical_compatible
    for name in ("iitb_core", "iitb_core.browser", "iitb_core.moodle"):
        sys.modules.pop(name, None)

# --- downloads: the setting round-trips and survives being read back -------
# Exercised through the command that writes it, the accessor the download
# commands read it with, and each of the three fetches that consume it.

with tempfile.TemporaryDirectory() as home:
    real_home = os.environ.get(HOME_ENV)
    os.environ[HOME_ENV] = home
    try:
        from iitb import config

        check(config.download_dir() is None, "an unset default should read as None")

        target = Path(home) / "Downloads" / "iitb"
        status, body = run("downloads", "set-default", str(target))
        check(status == 0, f"set-default: exit {status} != 0")
        check(body.get("ok") is True, "set-default: envelope is not a success")
        check(
            body["data"]["downloadDir"] == str(target.resolve()),
            "set-default: stored path is not the resolved absolute one",
        )
        check(body["data"]["created"] is True, "set-default: should have created it")
        check(target.is_dir(), "set-default: directory was not created")

        check(
            config.download_dir() == target.resolve(),
            "the stored default did not round-trip",
        )
        # Round-tripping through this module proves nothing about the seam: the
        # core resolves the same setting out of the same file whenever it is not
        # handed one, so the key on disk is a shared contract and this pins it.
        # Spelt differently on the two sides, `set-default` writes a setting the
        # core never finds, and every check above still passes.
        stored = json.loads(
            (Path(home) / ".config" / "iitb" / "config.json").read_text("utf-8")
        )
        check(
            stored.get("downloadsDir") == str(target.resolve()),
            f"set-default wrote {sorted(stored)}, not the key the core reads",
        )

        # `moodle fetch` is the setting's first consumer, and the half of it
        # this repo owns is: no --out and no default is 203, decided before
        # anything touches the network. The core is replaced here so that a
        # regression shows up as "it called the core" rather than as a browser
        # starting during a check that is supposed to need nothing live.
        reached = []
        canonical_call = core.call
        try:
            core.call = lambda *a, **k: reached.append((a, k)) or {}

            (Path(home) / ".config" / "iitb" / "config.json").unlink()
            fails_with(["moodle", "fetch", "12"], 203)
            check(not reached, "fetch reached the core with nowhere to write")

            run("downloads", "set-default", str(Path(home) / "dl"))
            status, body = run("moodle", "fetch", "12")
            check(status == 0, f"fetch with a default configured: exit {status} != 0")
            check(len(reached) == 1, "fetch with a default did not reach the core")
            # --out is passed through untouched: resolving it, including the
            # per-portal subfolder under the default, is the core's job.
            check(
                reached and reached[0][1].get("out") is None,
                "fetch invented an --out instead of leaving the default to the core",
            )
            reached.clear()
            run("moodle", "fetch", "12", "--out", "/tmp/x", "--force")
            check(
                reached and reached[0][1] == {"target": "12", "out": "/tmp/x", "force": True},
                f"fetch passed {reached and reached[0][1]} to the core",
            )

            # `mail fetch` shares the setting and the pre-flight. It is the one
            # where finding out afterwards costs the most: the fetch thrown
            # away has already pulled somebody's whole message down.
            reached.clear()
            (Path(home) / ".config" / "iitb" / "config.json").unlink()
            fails_with(["mail", "fetch", "12"], 203)
            check(not reached, "mail fetch reached the core with nowhere to write")

            run("downloads", "set-default", str(Path(home) / "dl"))
            reached.clear()
            run("mail", "fetch", "12", "--mailbox", "Sent", "--out", "/tmp/x", "--force")
            check(
                reached and reached[0][1] == {
                    "uid": 12, "mailbox": "Sent", "out": "/tmp/x", "force": True
                },
                f"mail fetch passed {reached and reached[0][1]} to the core",
            )
            reached.clear()
            run("mail", "fetch", "12")
            check(
                reached and reached[0][1].get("out") is None,
                "mail fetch invented an --out instead of leaving the default and "
                "its per-portal subfolder to the core",
            )

            # `downloads fetch` is the third consumer and makes the same
            # pre-flight. The url reaches the core exactly as it was typed:
            # deciding which services are downloadable is the core's, and a
            # shell that rewrote a url would be guessing on the operator's
            # behalf about a link it cannot read.
            reached.clear()
            (Path(home) / ".config" / "iitb" / "config.json").unlink()
            fails_with(["downloads", "fetch", "scheme://host/f.pdf"], 203)
            check(not reached, "downloads fetch reached the core with nowhere to write")

            run("downloads", "set-default", str(Path(home) / "dl"))
            reached.clear()
            run("downloads", "fetch", " scheme://host/a%20file.pdf ", "--force")
            check(
                reached and reached[0][1] == {
                    "url": "scheme://host/a%20file.pdf", "out": None, "force": True
                },
                f"downloads fetch passed {reached and reached[0][1]} to the core",
            )
        finally:
            core.call = canonical_call

        # A path that is a file, not a directory, is a usage error.
        occupied = Path(home) / "file.txt"
        occupied.write_text("x", encoding="utf-8")
        fails_with(["downloads", "set-default", str(occupied)], 202)

        # Unparseable settings are 190, not a crash and not a silent reset
        # to "no default", which would send a download somewhere unexpected.
        (Path(home) / ".config" / "iitb" / "config.json").write_text("{[", "utf-8")
        try:
            config.download_dir()
            check(False, "unreadable settings did not raise")
        except CliError as exc:
            check(exc.code == 190, f"unreadable settings raised {exc.code}, not 190")
    finally:
        if real_home is None:
            os.environ.pop(HOME_ENV, None)
        else:
            os.environ[HOME_ENV] = real_home

# --- metrics: local counts that cannot leak and cannot break a command -----
# Four properties, and every one of them is the feature rather than a detail
# of it: dispatching counts, the file holds command names and nothing the
# operator typed, the opt-out really stops the writing, and a counter that
# cannot be written changes neither stdout nor the exit code. The core is
# replaced throughout so that counting a portal command costs no network.


def raw(*argv):
    """Run the CLI and return its exit code with stdout exactly as written."""
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


with tempfile.TemporaryDirectory() as home:
    real_home = os.environ.get(HOME_ENV)
    os.environ[HOME_ENV] = home
    os.environ.pop(metrics.OPT_OUT, None)
    counter = Path(home) / ".config" / "iitb" / "metrics.json"
    canonical_call = core.call
    try:
        core.call = lambda *a, **k: {}

        # Nothing has run yet, and asking does not create anything.
        status, body = run("metrics")
        check(status == 0, f"metrics: exit {status} != 0")
        check(
            body.get("data") == {
                "commands": {}, "total": 0, "file": str(counter),
                "log": str(counter.parent / "logs" / "runs.jsonl"), "counting": True
            },
            f"metrics on a fresh machine returned {body.get('data')}",
        )
        check(not counter.exists(), "the readout created a counter file by reading")

        # Dispatching counts, once per run, under the dotted command path.
        run("downloads", "set-default", str(Path(home) / "dl"))
        run("downloads", "set-default", str(Path(home) / "dl"))
        run("placements", "blog", "posts")
        run("mail", "list", "--mailbox", "Some Folder", "--search", "a-private-phrase")
        check(counter.is_file(), "four dispatched commands wrote no counter file")
        stored = json.loads(counter.read_text(encoding="utf-8")) if counter.is_file() else {}
        check(
            stored == {
                "downloads.set-default": 2,
                "placements.blog.posts": 1,
                "mail.list": 1,
            },
            f"four runs of three commands counted as {stored}",
        )

        # The file is command names and numbers, and it is safe to hand to
        # anyone. Every key is a real leaf of the command tree, which is the
        # strong form of that promise: a key the operator typed cannot be one.
        known = {".".join(path) for path in leaves(cli.build_parser())}
        check(
            set(stored) <= known,
            f"the counter holds {sorted(set(stored) - known)}, which are not commands",
        )
        check(
            all(isinstance(count, int) for count in stored.values()),
            "the counter holds something that is not a count",
        )
        text = counter.read_text(encoding="utf-8")
        for typed in ("a-private-phrase", "Some Folder", str(Path(home) / "dl")):
            check(typed not in text, f"the counter recorded {typed!r}, which was typed")

        # Every leaf, dispatched for real, and the file it leaves behind.
        # The table has to cover the tree exactly, so a command added later
        # without a line here fails this rather than going uncounted and
        # unchecked. `mail login` is dispatched too, with its prompts
        # replaced: it is a leaf, so it counts, and stubbing it is cheaper
        # than carving an exception into the rule.
        elsewhere = str(Path(home) / "out")
        dispatched = {
            ("browser", "login"): ["browser", "login"],
            ("browser", "start"): ["browser", "start"],
            ("browser", "attach"): ["browser", "attach"],
            ("browser", "status"): ["browser", "status"],
            ("browser", "sso-status"): ["browser", "sso-status"],
            ("browser", "stop"): ["browser", "stop"],
            ("placements", "jobs"): ["placements", "jobs"],
            ("placements", "job"): ["placements", "job", "12"],
            ("placements", "deadlines"): ["placements", "deadlines"],
            ("placements", "applications"): ["placements", "applications"],
            ("placements", "blog", "posts"): ["placements", "blog", "posts"],
            ("placements", "blog", "post"): ["placements", "blog", "post", "12"],
            ("moodle", "courses"): ["moodle", "courses"],
            ("moodle", "course"): ["moodle", "course", "XX 101"],
            ("moodle", "deadlines"): ["moodle", "deadlines"],
            ("moodle", "grades"): ["moodle", "grades"],
            ("moodle", "fetch"): ["moodle", "fetch", "12", "--out", elsewhere],
            ("mail", "login"): ["mail", "login", "someone"],
            ("mail", "mailboxes"): ["mail", "mailboxes"],
            ("mail", "list"): ["mail", "list", "--search", "another-private-phrase"],
            ("mail", "read"): ["mail", "read", "12", "--mailbox", "Some Folder"],
            ("mail", "fetch"): ["mail", "fetch", "12", "--out", elsewhere],
            ("asc", "login"): ["asc", "login"],
            ("asc", "logout"): ["asc", "logout"],
            ("asc", "courses"): ["asc", "courses"],
            ("asc", "grades"): ["asc", "grades"],
            ("asc", "cpi"): ["asc", "cpi"],
            ("asc", "timetable"): ["asc", "timetable"],
            ("asc", "attendance"): ["asc", "attendance"],
            ("asc", "catalog"): ["asc", "catalog"],
            ("asc", "slot-pattern"): ["asc", "slot-pattern"],
            ("asc", "gradestats"): ["asc", "gradestats", "XX 101"],
            ("asc", "bulletin"): ["asc", "bulletin", "--batch", "2026", "--program", "0"],
            ("asc", "syllabus"): ["asc", "syllabus", "XX 101"],
            ("asc", "curriculum"): ["asc", "curriculum"],
            ("asc", "prereqs"): ["asc", "prereqs"],
            ("asc", "criteria"): ["asc", "criteria"],
            ("asc", "export"): ["asc", "export", "running-courses", "--out", elsewhere],
            ("enrollment", "status"): ["enrollment", "status"],
            ("enrollment", "waitlist"): ["enrollment", "waitlist"],
            ("enrollment", "courses"): ["enrollment", "courses", "--search", "a-private-phrase"],
            ("enrollment", "check"): ["enrollment", "check", "XX 101"],
            ("enrollment", "history"): ["enrollment", "history"],
            ("downloads", "set-default"): ["downloads", "set-default", elsewhere],
            ("downloads", "fetch"): [
                "downloads", "fetch", "scheme://host/a%20file.pdf",
                "--out", elsewhere,
            ],
            ("version",): ["version"],
            ("verify",): ["verify"],
        }
        # `metrics` is the one leaf that is deliberately not counted.
        check(
            set(dispatched) | {("metrics",)} == set(leaves(cli.build_parser())),
            "the dispatch table and the command tree have drifted apart; every "
            "leaf but `metrics` needs a line in it",
        )

        # The name a count is filed under, read off the parser rather than off
        # a file. `record` strips defensively, so a space introduced up here
        # would be absorbed before it reached disk and every file-level check
        # would still pass while the cause sat there unnoticed. This is the
        # layer that names it, and it is the one that fails first.
        built = cli.build_parser()
        for path, argv in dispatched.items():
            resolved = built.parse_args(list(argv)).command_path
            check(
                resolved == ".".join(path),
                f"`iitb {' '.join(path)}` resolves to the count name {resolved!r}",
            )
            check(
                isinstance(resolved, str) and resolved == resolved.strip(),
                f"`iitb {' '.join(path)}` resolves to a count name carrying "
                f"surrounding whitespace: {resolved!r}",
            )

        counter.unlink()
        quiet = io.StringIO()
        canonical_stderr, canonical_getpass, canonical_ask = (
            sys.stderr, cli.getpass.getpass, cli.ask
        )
        try:
            sys.stderr = quiet
            cli.getpass.getpass = lambda prompt="", stream=None: "a-private-token"
            cli.ask = lambda prompt: "someone"
            for argv in dispatched.values():
                run(*argv)
        finally:
            sys.stderr, cli.getpass.getpass, cli.ask = (
                canonical_stderr, canonical_getpass, canonical_ask
            )

        every = json.loads(counter.read_text(encoding="utf-8"))
        # The property the trailing-space defect broke, named directly rather
        # than left to follow from the leaf check: a key is exactly itself
        # stripped. Whitespace on either side splits one command's runs over
        # two rows, and it does it silently.
        for name in every:
            check(
                name == name.strip(),
                f"the counter wrote {name!r}, which carries surrounding whitespace",
            )
        check(
            set(every) == {".".join(path) for path in dispatched},
            "dispatching every leaf did not count every leaf exactly once under "
            f"its own name: {sorted(set(every) ^ {'.'.join(p) for p in dispatched})}",
        )
        check(
            set(every.values()) == {1},
            f"one run of each leaf counted as {sorted(set(every.values()))}",
        )
        written = counter.read_text(encoding="utf-8")
        for typed in ("a-private-phrase", "a-private-token", "Some Folder", elsewhere):
            check(typed not in written, f"the counter recorded {typed!r}, which was typed")

        # A file that already holds a split key is repaired rather than
        # believed: the two rows are one command's runs and adding them is the
        # only reading that throws none of them away. It heals in memory when
        # read and reaches disk on the next run that records anything, because
        # reading the counts must never write to them.
        counter.write_text(
            json.dumps(
                {"moodle.courses ": 3, "moodle.courses": 21, " mail.list": 2,
                 "mail.list": 5, "   ": 9}
            ),
            encoding="utf-8",
        )
        before_healing = counter.read_text(encoding="utf-8")
        status, body = run("metrics")
        check(status == 0, f"a split counter made the readout exit {status}")
        check(
            body.get("data", {}).get("commands") == {"moodle.courses": 24, "mail.list": 7},
            f"a split counter read back as {body.get('data', {}).get('commands')}",
        )
        check(body.get("data", {}).get("total") == 31, "healing lost or invented runs")
        check(
            counter.read_text(encoding="utf-8") == before_healing,
            "the readout rewrote the counter file; reading is not writing",
        )
        run("moodle", "courses")
        check(
            json.loads(counter.read_text(encoding="utf-8"))
            == {"moodle.courses": 25, "mail.list": 7},
            "the repair did not reach disk on the next run that recorded anything",
        )
        # Back to the four runs of three commands the sections below expect.
        counter.unlink()
        run("downloads", "set-default", str(Path(home) / "dl"))
        run("downloads", "set-default", str(Path(home) / "dl"))
        run("placements", "blog", "posts")
        run("mail", "list", "--mailbox", "Some Folder", "--search", "a-private-phrase")
        stored = json.loads(counter.read_text(encoding="utf-8"))

        # The readout reports them, and is not itself in them.
        status, body = run("metrics")
        check(body.get("data", {}).get("commands") == stored, "the readout lost counts")
        check(body.get("data", {}).get("total") == 4, "the readout mis-totalled")
        check(
            "metrics" not in body.get("data", {}).get("commands", {}),
            "the readout counted itself, which makes it the loudest thing it reports",
        )

        # The opt-out stops the writing and nothing else.
        os.environ[metrics.OPT_OUT] = "1"
        before = counter.read_text(encoding="utf-8")
        status, body = run("downloads", "set-default", str(Path(home) / "dl"))
        check(status == 0, f"a command with counting off: exit {status} != 0")
        check(
            counter.read_text(encoding="utf-8") == before,
            f"{metrics.OPT_OUT} did not stop the counter being written",
        )
        status, body = run("metrics")
        check(status == 0, f"the readout with counting off: exit {status} != 0")
        check(
            body.get("data", {}).get("counting") is False,
            "the readout does not report that counting is switched off",
        )
        check(
            body.get("data", {}).get("commands") == stored,
            "counting off also stopped the readout, which only reads a file",
        )
        del os.environ[metrics.OPT_OUT]

        # A counter that cannot be written changes nothing a caller can see:
        # same bytes on stdout, same exit code. A directory where the file
        # goes is the failure that survives any permission model.
        counter.unlink()
        counter.mkdir()
        broken_status, broken_text = raw("downloads", "set-default", str(Path(home) / "dl"))
        counter.rmdir()
        working_status, working_text = raw("downloads", "set-default", str(Path(home) / "dl"))
        check(
            (broken_status, broken_text) == (working_status, working_text),
            "an unwritable counter changed what the command printed or returned",
        )
        check(broken_status == 0, f"an unwritable counter made the command exit {broken_status}")

        # A corrupt counter reads as no counts rather than as a failure, and
        # the next run replaces it instead of inheriting the damage.
        counter.write_text("{[", encoding="utf-8")
        status, body = run("metrics")
        check(status == 0, f"a corrupt counter made the readout exit {status}")
        check(body.get("data", {}).get("commands") == {}, "a corrupt counter was believed")
        run("placements", "applications")
        check(
            json.loads(counter.read_text(encoding="utf-8")) == {"placements.applications": 1},
            "a run after a corrupt counter did not start it over",
        )

        # --reset forgets everything and says how much it forgot.
        run("placements", "applications")
        status, body = run("metrics", "--reset")
        check(status == 0, f"metrics --reset: exit {status} != 0")
        check(body.get("data", {}).get("cleared") == 2, "--reset mis-counted what it forgot")
        check(
            (body["data"]["commands"], body["data"]["total"]) == ({}, 0),
            "--reset reported the counts it found rather than the ones it left",
        )
        check(not counter.exists(), "--reset left the counter file behind")
        # Clearing nothing is not an error.
        status, body = run("metrics", "--reset")
        check(status == 0, f"a second --reset exited {status}")
        check(body.get("data", {}).get("cleared") == 0, "a second --reset forgot something")

        # A reset that cannot happen is reported, unlike a write that cannot
        # happen: one was asked for and the other was not.
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            run("placements", "applications")
            directory = counter.parent
            directory.chmod(0o500)
            try:
                fails_with(["metrics", "--reset"], 192)
            finally:
                directory.chmod(0o700)
            check(counter.exists(), "a failed --reset reported failure and still deleted")
    finally:
        core.call = canonical_call
        os.environ.pop(metrics.OPT_OUT, None)
        if real_home is None:
            os.environ.pop(HOME_ENV, None)
        else:
            os.environ[HOME_ENV] = real_home

# --- the run log: one line per run, on every way a run can end --------------
# Same promises as the counter, plus the ones a log adds: the line says how the
# run really ended, the file stays bounded, and two runs finishing together
# leave two whole lines.

with tempfile.TemporaryDirectory() as home:
    real_home = os.environ.get(HOME_ENV)
    os.environ[HOME_ENV] = home
    os.environ.pop(metrics.OPT_OUT, None)
    log = Path(home) / ".config" / "iitb" / "logs" / "runs.jsonl"
    previous = log.with_name("runs.jsonl.1")
    canonical_call, canonical_max = core.call, metrics.LOG_MAX_BYTES

    def lines(file=log):
        text = file.read_text(encoding="utf-8") if file.exists() else ""
        return [json.loads(line) for line in text.splitlines()]

    def raising(exc):
        def call(*a, **k):
            raise exc
        return call

    try:
        # Each way out: what the core does, and the exit and error it logs as.
        private = "a-private-phrase"
        argv = ["mail", "list", "--mailbox", "Some Folder", "--search", private]
        for label, outcome, expected in [
            ("success", lambda *a, **k: {"subject": private}, {"exit": 0}),
            ("a CliError", raising(CliError(110, detail=private)),
             {"exit": REGISTRY[110][1], "error": 110}),
            ("an unexpected exception", raising(RuntimeError(private)),
             {"exit": 1, "error": 105}),
            ("an interrupt", raising(KeyboardInterrupt()), {"exit": 1, "error": 105}),
        ]:
            log.unlink(missing_ok=True)
            core.call = outcome
            status, _ = run(*argv)
            logged = lines()
            check(len(logged) == 1, f"{label}: logged {len(logged)} lines, not 1")
            entry = logged[0] if logged else {}
            start, ms = entry.pop("start", ""), entry.pop("ms", None)
            check(
                entry == {"command": "mail.list", **expected},
                f"{label}: logged as {entry}",
            )
            check(entry.get("exit") == status, f"{label}: logged exit is not the real one")
            check(type(ms) is int and 0 <= ms < 60_000, f"{label}: duration is {ms!r}")
            check(
                bool(start) and datetime.fromisoformat(start).utcoffset() is not None,
                f"{label}: start {start!r} carries no offset",
            )
            text = log.read_text(encoding="utf-8") if log.exists() else ""
            for typed in (private, "Some Folder"):
                check(typed not in text, f"{label}: the run log recorded {typed!r}")
        core.call = lambda *a, **k: {}
        if os.name != "nt":
            check(log.stat().st_mode & 0o777 == 0o600, "the run log is not 0600")

        # The duration is the run's own, and covers the handler.
        core.call = lambda *a, **k: time.sleep(0.05) or {}
        run(*argv)
        check(lines()[-1]["ms"] >= 45, "the logged duration does not cover the work")
        core.call = lambda *a, **k: {}

        # No command resolved, so nothing ran and nothing is logged.
        before = log.read_bytes()
        for unresolved in (["--help"], ["mail", "list", "--help"], ["--version"], [],
                           ["nonsense"], ["mail", "list", "--nonsense", private]):
            run(*unresolved)
            check(log.read_bytes() == before, f"{unresolved} wrote to the run log")

        # The opt-out covers the log as well as the counts.
        os.environ[metrics.OPT_OUT] = "1"
        run(*argv)
        del os.environ[metrics.OPT_OUT]
        check(log.read_bytes() == before, f"{metrics.OPT_OUT} did not stop the run log")

        # Unwritable in two ways, and neither shows on stdout or in the exit
        # code. The file standing where the directory goes works as any user.
        expected_out = raw(*argv)
        log.unlink()
        log.mkdir()
        check(raw(*argv) == expected_out, "an unwritable run log changed the answer")
        shutil.rmtree(log.parent)
        log.parent.write_text("in the way", encoding="utf-8")
        check(raw(*argv) == expected_out, "an unwritable log directory changed the answer")
        log.parent.unlink()

        # Rotation: one previous file, each at most one line over the limit,
        # and nothing lost at the moment of rotating.
        metrics.LOG_MAX_BYTES = 300
        for count in range(1, 60):
            run(*argv)
            if count == 5:
                check(len(lines()) + len(lines(previous)) == 5, "rotating lost a line")
        metrics.LOG_MAX_BYTES = canonical_max
        check(
            sorted(item.name for item in log.parent.iterdir()) == [log.name, previous.name],
            "rotation left something other than the log and one previous file",
        )
        for file in (log, previous):
            check(0 < file.stat().st_size < 300 + 200, f"{file.name} outgrew the limit")
            check(all("command" in entry for entry in lines(file)), f"{file.name} is damaged")

        # The readout names the log, and --reset takes both files with it. What
        # is left is the reset's own line, because it is a run like any other.
        status, body = run("metrics")
        check(body["data"].get("log") == str(log), "the readout does not name the run log")
        check(lines()[-1]["command"] == "metrics", "the readout was not logged")
        status, body = run("metrics", "--reset")
        check(status == 0, f"--reset with a run log exited {status}")
        check(not previous.exists(), "--reset left the previous run log behind")
        check(
            [entry["command"] for entry in lines()] == ["metrics"],
            "--reset did not clear the run log",
        )

        # A log that will not go is a failed reset, and the counts survive it.
        run(*argv)
        log.unlink()
        log.mkdir()
        fails_with(["metrics", "--reset"], 192)
        check(metrics.read() != {}, "a reset that failed on the log still took the counts")
        log.rmdir()

        # Real processes, finishing on top of one another.
        program = (
            "import sys; sys.path.insert(0, sys.argv.pop(1)); "
            "import time; from iitb import metrics\n"
            # A real clock: Windows cannot convert a local time at the epoch.
            "for _ in range(200): metrics.log('mail.list', (time.time(), 0.0), 0, None)"
        )
        source_dir = str(Path(cli.__file__).resolve().parent.parent)
        writers = [
            subprocess.Popen([sys.executable, "-c", program, source_dir]) for _ in range(8)
        ]
        check(all(writer.wait() == 0 for writer in writers), "a concurrent writer failed")
        # ponytail: Windows has no atomic append through this call, so the count
        # is only promised elsewhere. See `metrics.log`.
        if os.name != "nt":
            check(len(lines()) == 1600, f"1600 concurrent runs left {len(lines())} lines")

        # The installed entry point, whole: it measures from the package import.
        log.unlink()
        program = (
            "import sys; sys.path.insert(0, sys.argv.pop(1)); import iitb, time; "
            "time.sleep(0.05); from iitb.cli import run; run()"
        )
        done = subprocess.run(
            [sys.executable, "-c", program, source_dir, "verify"], capture_output=True
        )
        check(done.returncode == 0 and not done.stderr, "the entry point did not run clean")
        check(
            [entry["command"] for entry in lines()] == ["verify"] and lines()[0]["ms"] >= 45,
            "the entry point does not measure from the package import",
        )
    finally:
        core.call, metrics.LOG_MAX_BYTES = canonical_call, canonical_max
        os.environ.pop(metrics.OPT_OUT, None)
        if real_home is None:
            os.environ.pop(HOME_ENV, None)
        else:
            os.environ[HOME_ENV] = real_home

# Counting is local, and the only guard that can say so in a public file is
# the shape one: this module may not name a url, a host, or anything that
# sends. The banned-import check over `src` covers the rest.
metrics_source = (
    Path(__file__).resolve().parent.parent / "src" / "iitb" / "metrics.py"
).read_text(encoding="utf-8")
for banned in ("import socket", "import urllib", "import http", "urlopen", "sendall"):
    check(
        banned not in metrics_source,
        f"the run counter contains {banned!r}; it is local only and sends nothing",
    )

# --- version is JSON on both routes, and --version points at the command ---

# This check runs with nothing installed as happily as it runs inside the
# install, and `version` answers differently in the two: an absent core is 498
# at exit 4, which is the failure the command exists to diagnose rather than a
# null version reported as a success. Both readings are checked, whichever one
# the environment running this is in.

if cli.installed("iitb-core") is None:
    fails_with(["version"], 498)
    fails_with(["--version"], 498)
else:
    status, body = run("version")
    check(status == 0, f"version: exit {status} != 0")
    check(body.get("ok") is True, "version: envelope is not a success")
    check(
        set(body.get("data", {})) == {"iitb", "iitb_core"},
        f"version: data is {sorted(body.get('data', {}))}, not both versions",
    )

    status, flagged = run("--version")
    check(status == 0, f"--version: exit {status} != 0")
    check(flagged.get("ok") is True, "--version: envelope is not a success")
    check(
        flagged.get("data", {}).get("use") == "iitb version",
        "--version does not point at the canonical command",
    )
    check(
        flagged.get("data", {}).get("iitb_core") == body.get("data", {}).get("iitb_core"),
        "--version and `version` disagree about the core version",
    )

# --- verify answers on a source install, with no stamp and no core ---

status, body = run("verify")
check(status == 0, f"verify: exit {status} != 0")
check(
    list(body.get("data", {})) == ["iitb", "license", "permissions", "for", "built_by"],
    f"verify: data keys are {list(body.get('data', {}))}",
)
check(
    (Path(cli.__file__).parent / "_stamp.py").exists() or body["data"]["for"] is None,
    "verify: an unstamped install claims a recipient",
)

# --version must never fall through to unknown_command, installed or not.
status, body = run("--version")
check(
    body.get("error", {}).get("name") != "unknown_command",
    "--version fell through to unknown_command",
)
check("iitb version" in cli.ROOT_HELP, "`iitb version` is not in the root help")
check("--version" in cli.ROOT_HELP, "`--version` is not in the root help")
check("iitb version" in cli.VERSION_HELP, "the version help does not name its command")

# --- every exit path prints one object, including the ones nobody planned --
# The defect this guards against is a non-zero exit with zero bytes on stdout:
# the consumer gets a parse error on empty input instead of `error.name`, and
# cannot tell "ask the operator" from "bad install" from "retry". So the check
# is not that a known failure maps correctly (above), it is that an *unknown*
# one is still an object. Each raise below is a different way of leaving
# through the floor.

for label, raised in [
    ("an unexpected exception", RuntimeError("boom")),
    ("an interrupt", KeyboardInterrupt()),
    ("a bare non-zero exit", SystemExit(7)),
]:
    with tempfile.TemporaryDirectory() as home:
        real_home = os.environ.get(HOME_ENV)
        os.environ[HOME_ENV] = home
        canonical = cli.report_version
        try:
            def explode(args, _raised=raised):
                raise _raised

            cli.report_version = explode
            status, body = run("version")
        finally:
            cli.report_version = canonical
            if real_home is None:
                os.environ.pop(HOME_ENV, None)
            else:
                os.environ[HOME_ENV] = real_home

        check(isinstance(body, dict), f"{label}: stdout is not one JSON object")
        error = body.get("error", {}) if isinstance(body, dict) else {}
        check(body.get("ok") is False if isinstance(body, dict) else False,
              f"{label}: envelope is not a failure")
        check(error.get("code") == 105, f"{label}: code {error.get('code')} != 105")
        check(error.get("name") == "internal_error", f"{label}: name is not internal_error")
        check(status == 1, f"{label}: exit {status} != 1")
        check(
            error.get("detail", "").startswith(type(raised).__name__),
            f"{label}: detail does not name the exception class",
        )
        log = Path(home) / ".config" / "iitb" / "logs" / "internal-error.log"
        check(log.is_file(), f"{label}: no traceback was logged")
        check(str(log) in error.get("detail", ""), f"{label}: detail does not name the log")
        if log.is_file():
            check(
                type(raised).__name__ in log.read_text(encoding="utf-8"),
                f"{label}: the log does not carry the traceback",
            )

# A payload the envelope cannot serialise prints the failure, not half an
# object followed by it. Streaming the JSON straight into stdout would.
canonical = cli.report_version
try:
    cli.report_version = lambda args: {"unserialisable": object()}
    status, body = run("version")
finally:
    cli.report_version = canonical
check(isinstance(body, dict), "an unserialisable payload did not print one object")
check(status == 1, f"an unserialisable payload exited {status}, not 1")

# ASC catalog options cross the shell/core seam without portal data here.
canonical_call = core.call
asc_calls = []
try:
    core.call = lambda *a, **k: asc_calls.append((a, k)) or {}
    for brief in (False, True):
        argv = ["asc", "catalog", "--dept", "XX", "--year", "2026",
                "--semester", "autumn"] + (["--brief"] if brief else [])
        status, body = run(*argv)
        check(status == 0, "catalog options did not dispatch")
        check(asc_calls[-1] == (("iitb_core.asc", "catalog"), {
            "dept": "XX", "year": 2026, "semester": "autumn", "brief": brief}),
            f"catalog options reached core as {asc_calls[-1]!r}")
    for extra, expected in (([], 10000), (["--daily-ceiling", "10000"], 10000),
                            (["--daily-ceiling", "25"], 25)):
        status, body = run("asc", "export", "running-courses", "--out", "unused", *extra)
        check(status == 0 and asc_calls[-1][1]["daily_ceiling"] == expected,
              "export daily ceiling was not forwarded")
    def paused(*a, **k):
        raise CliError(312, detail="ASC daily request ceiling of 25 reached; resume tomorrow")
    core.call = paused
    status, body = run("asc", "catalog", "--dept", "XX", "--brief")
    check(status == 1 and body.get("error", {}).get("code") == 312,
          "catalog ceiling failure lost error 312")
    check("25" in body.get("error", {}).get("detail", ""),
          "ceiling failure lost the active ceiling")
finally:
    core.call = canonical_call
for command in ("catalog", "export"):
    status, help_text = run("asc", command, "--help")
    check("10,000" in help_text and "one daily request counter" in help_text,
          f"{command} help omits the shared daily budget")
check("--brief" in cli.asc_help.ASC_CATALOG_HELP, "catalog help omits --brief")

check("iitb enrollment --help" in cli.asc_help.ASC_ROOT_HELP, "asc help omits enrollment")

# Enrollment options cross the seam under the names core uses.
enrollment_calls = []
try:
    core.call = lambda *a, **k: enrollment_calls.append((a[1], k)) or {}
    for argv, sent in (
        (["status"], ("status", {})), (["waitlist"], ("waitlist", {})),
        (["courses", "--search", "a b", "--slot", "5", "--type", "lab", "--section", "S1"],
         ("courses", {"search": "a b", "slot": "5", "type": "lab", "section": "S1"})),
        (["check", "XX 101", "--section", "S1"],
         ("check", {"code": "XX 101", "section": "S1"})),
        (["history", "--course", "XX 101"], ("history", {"course": "XX 101"})),
    ):
        status, body = run("enrollment", *argv)
        check(status == 0 and enrollment_calls[-1] == sent,
              f"enrollment {argv} reached core as {enrollment_calls[-1:]!r}")
finally:
    core.call = canonical_call
fails_with(["enrollment"], 200)
fails_with(["enrollment", "check"], 201)


# --- a CliError carries detail only when there is one ----------------------

check("detail" not in CliError(103).as_error(), "an empty detail should be dropped")
check(
    CliError(103, detail="x").as_error()["detail"] == "x",
    "a detail should survive into the error object",
)

# --- the shell imports nothing that implies a portal -----------------------
# A dependency says what the core does even when no string does. The one
# leak guard that can live in a public repo is the one whose own text gives
# nothing away: a list of forbidden portal field names would publish the
# field names. That check belongs to the human running the leak checklist
# against the diff, and to the private repo, not here.

source = "\n".join(
    path.read_text(encoding="utf-8")
    for path in (Path(__file__).resolve().parent.parent / "src").rglob("*.py")
)
for banned in ("import requests", "import httpx", "import urllib.request",
               "from bs4", "import lxml", "import selenium", "import cdp"):
    check(banned not in source, f"the shell must not {banned}")

# No address of any institute machine, in any string this repo authors. The
# guard is a shape rather than a list, which is what lets it live in a public
# file: it names no host, so it publishes nothing, and it still catches the one
# that gets pasted in from a core constant or a debugging session.
import re as _re  # noqa: E402  a leak guard, not part of the CLI

# The institute's domain is checked over everything this repo publishes, not
# only over `src`: the README and this file go out too, and a host is at least
# as likely to be pasted into an example as into a constant. The suffix alone
# is the whole test, so a bare domain and an address at it are caught the same
# way a subdomain is, and the pattern still names nothing. The url and
# host:port shapes stay on `src`, where a url of any kind is wrong; the README
# legitimately carries one.
repo = Path(__file__).resolve().parent.parent
published = source + "\n".join(
    (repo / name).read_text(encoding="utf-8")
    for name in ("README.md", "pyproject.toml", "tests/check.py")
)
# The operator's outgoing contact address is intentional public copy. Keep
# every other institute address and host covered by the same leak guard.
published_without_contact = published.replace("harshitsingh@iitb.ac.in", "")
check(
    _re.search(r"\.ac\.in", published_without_contact) is None,
    "this repo names the institute's own domain",
)

for pattern, what in [
    (r"[a-z]+://", "a url"),
    # The `host:port` shape, spelt without naming a port. A list of the ports
    # to watch for would itself be a disclosure, and a bare number cannot be
    # the test either: this registry is full of three-digit codes, several of
    # which collide with well known ports.
    (r"[A-Za-z0-9-]+\.[A-Za-z0-9-]+:\d+", "a host and port"),
]:
    found = _re.search(pattern, source)
    check(found is None, f"the shell source contains {what}")

# --- and none of that touched the operator's own state ----------------------
# Last, because it has to be true of everything above it. Every command this
# file dispatches writes a run count, so without the redirect at the top this
# check would quietly count its own dispatches into a real counter, and a run
# under a deliberately broken build would leave that damage in a real file.
# The redirect is one line and this is what holds it in place.

check(
    real_state() == UNTOUCHED,
    "this check wrote into the operator's own ~/.config/iitb/; it must run "
    "entirely against the scratch home set at the top of this file",
)
check(
    REAL_HOME is None or os.environ.get(HOME_ENV) != REAL_HOME,
    "this check finished with the home back on the operator's own directory, so "
    "anything added after this line would dispatch against their real state",
)

# ---------------------------------------------------------------------------

if failures:
    print(f"FAILED ({len(failures)}):", file=sys.stderr)
    for failure in failures:
        print(f"  {failure}", file=sys.stderr)
    sys.exit(1)
print(
    "ok: envelope, exit codes, error mapping, the core handshake, parsing, "
    "help, downloads, local run counts, the run log, version, no secret in argv, and one "
    "object on every exit path"
)
