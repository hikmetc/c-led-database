#!/usr/bin/env python3
"""When the manager continues a Research run by itself.

A research session ends when Claude Code ends: after its report, after a lost connection, or
while Firefox is still fetching full texts that failed at first. The run is then not over. This
module decides, from what the archive says about the run, what the manager does next. The
manager waits without a session (waiting costs no usage) and starts a session only when there
is something for it to do.

decide() changes nothing and starts nothing; server.py acts on its answer.
"""
import re

LIMIT = 5                 # sessions the manager starts by itself for one run, at most
STALLED_AFTER = 45        # minutes without any sign of the download before it is taken as over
BY_HAND_QUIET = 5         # minutes without a further full text opened by the user before a session reads them
FINAL = ("completed", "not applicable", "skipped")
SIGN_IN = re.compile(r"claude auth login|not logged in|failed to authenticate|authentication|invalid api key|oauth|"
                     r"sign[- ]in (?:has )?(?:expired|ended)|login reached its time limit|"
                     r"gemini_api_key|api_key_invalid|unauthenticated|permission_denied|exit code 41|"
                     r"google_genai_use_vertexai", re.I)
USAGE = re.compile(r"usage limit|limit reached|quota reached|rate limit|out of (?:extra )?usage|credit balance|"
                   r"resource_exhausted|quota exceeded|too many requests|\b429\b", re.I)
SIGN_IN_NOTE = ("Claude Code is not signed in. Use Sign in above; once you are signed in, the manager continues the run "
                "by itself.")
GEMINI_SIGN_IN_NOTE = ("Antigravity / Gemini CLI is not signed in. Run 'agy' (or 'gemini') once in Terminal, sign in with your Google AI Pro account, and use Continue.")


def _sign_in_note(facts):
    return GEMINI_SIGN_IN_NOTE if facts.get("provider") == "gemini" else SIGN_IN_NOTE


def decide(session, facts, record):
    """What to do about the last session of a run.

    session: {"state": running|stopped|done|failed|ended, "text": its last message or error}
    facts:   {"run": the run as research_view() gives it or None, "new_pdfs": full texts that
              arrived after the last table or report, "online": the model service can be
              reached, "signed_in": the CLI is signed in (True, False, or None when unknown),
              "provider": "claude" | "gemini" (default "claude"),
              "minutes_since_end": since the session ended}
    record:  {"count": sessions already started by the manager for this run, "off": bool}

    Returns (action, text): action is "none", "wait", "continue", "needs_user" or "done"."""
    action, text = _decide(session, facts, record)
    if action == "continue" and facts.get("signed_in") is False:
        return "needs_user", _sign_in_note(facts)        # a session would only fail: sign in first
    return action, text


def _decide(session, facts, record):
    state = session.get("state")
    if state == "running":
        return "none", ""
    if record.get("off"):
        return "none", "Continuing by itself is switched off for this run."
    if state == "stopped":
        return "none", ""
    count = int(record.get("count") or 0)
    run = facts.get("run") or {}
    stages = run.get("stages") or {}
    is_gemini = facts.get("provider") == "gemini"

    if state != "done":                               # ended with an error, or without a result
        text = session.get("text") or ""
        if SIGN_IN.search(text):
            if facts.get("signed_in") is not True:
                return "needs_user", _sign_in_note(facts)
            # signed in again since then: the run goes on like after any other error
        elif USAGE.search(text):
            plan_name = "Gemini API / Google quota" if is_gemini else "your Claude plan"
            return "needs_user", (f"The session ended at a usage limit of {plan_name}. The manager does not start it "
                                  "again by itself; use Continue (or start the search again) when the limit has reset.")
        if count >= LIMIT:
            return "needs_user", f"The manager has already continued this run {LIMIT} times by itself. Use Continue to go on."
        if not facts.get("online"):
            return "wait", "The session lost its connection. The manager continues the run when the internet is back."
        pause = 2 * (count + 1)                       # minutes: a little longer after each try
        if (facts.get("minutes_since_end") or 0) < pause:
            return "wait", "The session ended with an error. The manager continues the run in a moment."
        return "continue", "the last session ended with an error"

    if not run:
        return "done", ""
    status = str(run.get("status") or "").lower()
    active = bool(run.get("downloading") or run.get("queued") or status.startswith(("retrying", "downloading", "queued")))
    if active:
        quiet = [m for m in (run.get("poll_minutes"), run.get("update_minutes")) if m is not None]
        stalled = bool(quiet) and min(quiet) > STALLED_AFTER
        if not stalled:
            got = f" ({run.get('downloaded')} of {run.get('total')} so far)" if run.get("total") else ""
            note = f"Full texts are still being fetched{got}. The manager waits, without a session, and continues the run when the download is over."
            if (run.get("poll_minutes") or 0) > 10:
                note += f" Firefox has not asked for the queue for {int(run['poll_minutes'])} minutes: open Firefox, with your university access."
            return "wait", note
    if run.get("md_running"):
        return "wait", "The PDF converter is still working. The manager continues the run when it is done."
    unfinished = [k for k in ("screening", "conversion", "extraction", "report")
                  if k in stages and not str(stages[k] or "").lower().startswith(FINAL)]
    new = int(facts.get("new_pdfs") or 0)
    if not new and not unfinished:
        return "done", ""
    if count >= LIMIT:
        return "needs_user", f"The manager has already continued this run {LIMIT} times by itself. Use Continue to go on."
    if not facts.get("online"):
        return "wait", "There is more to do, but the Claude service cannot be reached. The manager continues the run when the internet is back."
    by_hand = run.get("by_hand_minutes")
    if new and by_hand is not None and by_hand < BY_HAND_QUIET:
        return "wait", (f"{new} full text{'s' if new != 1 else ''} you opened yourself arrived. The manager continues the run once no further "
                        f"one has come for {BY_HAND_QUIET} minutes (in about {max(1, round(BY_HAND_QUIET - by_hand))} min), so that one session reads them all.")
    if new:
        return "continue", f"{new} full text{'s' if new != 1 else ''} arrived after the last session read the others"
    return "continue", "not finished: " + ", ".join(unfinished)
