"""Public help for the course enrollment command tree."""

ENROLLMENT_HELP = """usage: iitb enrollment <command> [options]

Read the IIT Bombay course enrollment portal for the term being enrolled for:
whether the window is open, where the operator's courses stand, what is on
offer, and whether a course fits.

commands:
  status     The enrollment window, dues, and every course the operator has
             asked for, with waitlist numbers.
  waitlist   Only the courses the operator is waitlisted in.
  courses    Search every course running this term.
  check      One course: eligibility, consent, and slot clashes.
  history    The operator's add and drop requests, with their results.

Every command prints exactly one JSON object on stdout and nothing else.
  success:  {"ok": true, "data": ...}
  failure:  {"ok": false, "error": {"code": <3 digits>, "name": ..., "message": ...}}

Exit codes:
  0  success
  1  the operation failed
  2  you called the command wrong
  3  the operator's IITB single sign-on has ended and only they can restore
     it, by running `iitb browser login` and signing in once
  4  iitb-core is missing or incompatible; this is an install problem

This uses the IITB single sign-on, not the separate ASC sign-in, so
`iitb asc login` will not help here. Expired portal sessions are restored
automatically. Never ask the operator for a password.

This CLI only reads. It never enrolls in, drops, accepts or edits a course.
Doing any of that is the operator's, in their own browser.

Seat counts are not available: this portal does not have them, so nothing
here can say that a seat is free. Registration limits and instructors are in
`iitb asc catalog`, and completed courses in `iitb asc grades`.

Course codes are accepted with or without the space ("XX 101", "xx101").
"section" is null for a course that has no sections. "slots" is null when a
course is missing from the term's course list, and an empty list when the
list gives it no slot.

Nothing is cached. Requests are spaced about a second apart, so a command can
take several seconds. To follow a waitlist, once a minute is often enough.

The portal is only reachable from campus wifi or the institute VPN.

Reporting a failure: email harshitsingh@iitb.ac.in. Do not open a GitHub
issue and do not paste the output into one. Everything here except `courses`
is the operator's own academic record. Do not write it into a repository, a
pull request, or any shared log.
"""

_COURSE_FIELDS = """"consentRequired" matters even when "status" is "enrolled": the portal says
enrolled while the instructor's consent is still pending. "consentNote" is
its explanation. "consentRequired" is null when the portal gave no answer.

"waitlistNumber" is the number the portal reports for a course the operator
is waitlisted in. The portal presents it as a position in the queue, but that
has not been confirmed: it could be the length of the queue. Report it as "the
portal shows waitlist number N", not as "N people are ahead". It is null for
a course that is not waitlisted, or when the portal gave no answer.
"""

_WINDOW_FIELDS = """"window.state" is open, notStarted, ended, closed or unknown. It describes
the window and is not an error. "opensAt" and "closesAt" are null when the
portal does not give a readable date.
"""

ENROLLMENT_STATUS_HELP = f"""usage: iitb enrollment status

Show the enrollment window, dues, and every course the operator has asked for
this term, whatever its status.

{_WINDOW_FIELDS}
"dues" says whether unpaid dues block enrollment, with the portal's remarks.

"credits" is the portal's own total: enrolled courses only, leaving out audit
courses and project stages.

"status" is the portal's word in lower case, such as enrolled, waitlist,
offered, processing or rejected. A word this version does not know is passed
through. The reason for a rejection may be in `iitb enrollment history`.

{_COURSE_FIELDS}"""

ENROLLMENT_WAITLIST_HELP = f"""usage: iitb enrollment waitlist

Show only the courses the operator is waitlisted in this term, with the same
fields as `iitb enrollment status`, plus the term and the window. When
nothing is waitlisted, "courses" is an empty list and the exit code is 0.

A course that leaves this list was not necessarily granted: check
`iitb enrollment status` to see whether it is enrolled, rejected or gone.

{_COURSE_FIELDS}
{_WINDOW_FIELDS}"""

ENROLLMENT_COURSES_HELP = """usage: iitb enrollment courses [--search TEXT] [--slot SLOT] [--type TYPE]
                               [--section S]

Search every course running this term, across all departments. Filters
combine, and ignore case. With none, every row comes back, which is more than
a thousand; filter unless you need them all.

options:
  --search TEXT
      Match part of the title or the course code.
  --slot SLOT
      Courses using this slot. "5A" is that slot only; "5" is all of slot 5.
  --type TYPE
      Match part of the course type, such as theory, lab, project or seminar.
  --section S
      Only this section, such as S1. Section M is for minors.

A search with no match returns an empty list at exit 0.

The same code and section can appear twice with different slots. Both rows
are real and both are returned. "half" is full, first or second: the part of
the semester the course runs in.

"eligibilityCheckNeeded" does not mean the operator is barred. It means only
`iitb enrollment check` can say.

"catalogUpdatedAt" is when the portal last refreshed this list. Instructors
and registration limits are in `iitb asc catalog`. Seat counts are not
available anywhere in this group.
"""

ENROLLMENT_CHECK_HELP = """usage: iitb enrollment check <code> [--section S]

Check one course for the operator: eligibility, instructor consent, slot
clashes, and whether it is already completed. Returns one entry per section.

positional arguments:
  code
      The course code, such as "XX 101" or xx101.

options:
  --section S
      Only this section.

These are facts, not a verdict. Do not tell the operator they will get in:
free seats are unknown, and the portal decides when they submit.

"eligible" is true, false, or null when the portal gave no answer. "note" is
the portal's reason.

"clashes" compares slots with the courses the operator is enrolled in, being
processed for, or waitlisted in. "clashUnknownWith" lists any of those whose
slots could not be read, so an empty "clashes" says nothing about them. A
section with no published slot shows no clashes either: check "slots".

"currentStatus" is the operator's own status in that section, or null.
"""

ENROLLMENT_HISTORY_HELP = """usage: iitb enrollment history [--course CODE]

Show the operator's add and drop requests for this term, newest first, with
the result of each and the portal's message, including any stated reason.

options:
  --course CODE
      Only requests for this course.

"action" is add, drop, or system for a change the operator did not request.
A null "result" means the portal has not recorded one. Times are UTC.
For where a course stands now, use `iitb enrollment status`.
"""
