#!/usr/bin/env python3
"""When the manager continues a research run by itself (manager/autocontinue.py)."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import autocontinue as A  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


done = {"screening": "completed", "download": "completed (with missing)", "conversion": "completed", "extraction": "completed", "report": "completed"}
run = lambda **k: dict({"run_id": "r", "stages": done, "status": "report ready", "downloaded": 23, "total": 36}, **k)
act = lambda state, facts, record=None, text="": A.decide({"state": state, "text": text}, dict({"online": True, "minutes_since_end": 60}, **facts), record or {"count": 0})

ok(act("running", {"run": run()})[0] == "none", "a running session is left alone")
ok(act("stopped", {"run": run(stages=dict(done, report="pending"))})[0] == "none", "a session the user stopped is never continued")
ok(act("done", {"run": run()})[0] == "done", "a finished run with nothing new is done")
ok(act("done", {"run": None})[0] == "done", "a session without a run is done")

# the download goes on after the session
a, t = act("done", {"run": run(status="retrying (partial ready)", downloading=True, poll_minutes=2, update_minutes=3)})
ok(a == "wait" and "23 of 36" in t and "Firefox has not" not in t, "while full texts are still fetched the manager waits, without a session")
a, t = act("done", {"run": run(status="retrying (partial ready)", downloading=True, poll_minutes=21, update_minutes=16)})
ok(a == "wait" and "Firefox has not asked for the queue for 21 minutes" in t, "...and says when Firefox is not asking for the queue")
ok(act("done", {"run": run(status="retrying (partial ready)", downloading=True, poll_minutes=90, update_minutes=80), "new_pdfs": 0})[0] == "done",
   "a download with no sign of life for 45 minutes is taken as over")
ok(act("done", {"run": run(status="retrying (partial ready)", downloading=True, poll_minutes=90, update_minutes=3)})[0] == "wait",
   "...but not while its record is still being updated")
a, t = act("done", {"run": run(), "new_pdfs": 4})
ok(a == "continue" and "4 full texts arrived" in t, "full texts that arrived after the last conversion start a session")
ok(act("done", {"run": run(status="retrying", downloading=True, poll_minutes=1, update_minutes=1), "new_pdfs": 4})[0] == "wait", "...once the download is over, not before")
ok(act("done", {"run": run(md_running=True), "new_pdfs": 2})[0] == "wait", "the PDF converter is waited for")
a, t = act("done", {"run": run(stages=dict(done, extraction="pending", report="pending"))})
ok(a == "continue" and "extraction, report" in t, "a run whose extraction or report is not finished is continued")
ok(act("done", {"run": run(stages=dict(done, download="running (attempt 2)"))})[0] == "done", "the download stage alone does not hold a run open")
ok(act("done", {"run": run(stages=dict(done, extraction="not applicable", report="completed (v3)"))})[0] == "done", "'not applicable' and 'completed (v3)' are finished")

# a session that ended with an error
ok(act("ended", {"run": run(), "online": False}, text="API Error: Can't reach the API server - check your internet or DNS (ENOTFOUND)")[0] == "wait", "after a lost connection the manager waits for the internet")
ok(act("ended", {"run": run(), "online": True}, text="API Error: Can't reach the API server")[0] == "continue", "...and continues when it is back")
ok(act("failed", {"run": run(), "minutes_since_end": 1}, text="API Error: 529 overloaded")[0] == "wait", "a short pause before trying again")
ok(act("failed", {"run": run(), "minutes_since_end": 5}, {"count": 2}, text="API Error: 529")[0] == "wait" and act("failed", {"run": run(), "minutes_since_end": 7}, {"count": 2}, text="API Error: 529")[0] == "continue",
   "the pause grows with every try")
for text in ("Claude usage limit reached. Your limit will reset at 4pm", "Credit balance is too low"):
    ok(act("failed", {"run": run()}, text=text)[0] == "needs_user", f"not continued by itself: {text[:30]}")
auth = "Failed to authenticate: this login reached its time limit and cannot be renewed. Run `claude auth login` to sign in again"
a, t = act("ended", {"run": None, "signed_in": False}, text=auth)
ok(a == "needs_user" and "Sign in" in t, "a session that stopped at the sign-in waits for the user to sign in")
ok(act("ended", {"run": None, "signed_in": True}, text=auth)[0] == "continue", "...and goes on by itself once Claude Code is signed in again")
ok(act("ended", {"run": run(), "signed_in": None}, text="OAuth token has expired")[0] == "needs_user", "while the sign-in cannot be checked, nothing is started")
ok(act("done", {"run": run(), "new_pdfs": 2, "signed_in": False})[0] == "needs_user", "no session is started while Claude Code is signed out")

# limits and the switch
ok(act("done", {"run": run(), "new_pdfs": 3}, {"count": A.LIMIT})[0] == "needs_user" and act("ended", {"run": run()}, {"count": A.LIMIT}, text="API Error")[0] == "needs_user",
   "after five sessions of its own the manager stops and says so")
ok(act("done", {"run": run(), "new_pdfs": 3}, {"count": 0, "off": True})[0] == "none", "switched off for this run, nothing is started")
ok(act("done", {"run": run(), "new_pdfs": 3, "online": False})[0] == "wait", "no session is started while the Claude service cannot be reached")

# Gemini CLI quota (429 / RESOURCE_EXHAUSTED) and auth errors (exit code 41 / GEMINI_API_KEY)
for text in ("Error 429: RESOURCE_EXHAUSTED - Quota exceeded for quota metric", "HTTP 429 Too Many Requests"):
    a, t = act("failed", {"run": run(), "provider": "gemini"}, text=text)
    ok(a == "needs_user" and "Gemini" in t, f"Gemini quota stops auto-continue: {text[:30]}")
for text in ("GEMINI_API_KEY is not set (exit code 41)", "API_KEY_INVALID: authentication failed"):
    a, t = act("ended", {"run": run(), "provider": "gemini", "signed_in": False}, text=text)
    ok(a == "needs_user" and "signed in" in t.lower(), f"Gemini auth stops auto-continue: {text[:30]}")
ok(act("done", {"run": run(), "new_pdfs": 2, "provider": "gemini", "signed_in": False})[0] == "needs_user",
   "no Gemini session is started while Gemini CLI is unauthenticated")
# the plan's usage window (what Claude Code really reports)
import time
said = "You've hit your 5-hour limit \u00b7 resets 7:20pm (Europe/Istanbul)"
ok(A.USAGE.search(said) and act("ended", {"run": run()}, text=said)[0] == "needs_user", "the limit message of Claude Code is recognised")
ok(act("failed", {"run": run()}, text="Extraction of 429 rows failed: file not found")[0] == "continue", "the number 429 in ordinary text is not a usage limit")
soon = {"window": "five_hour", "resets": time.time() + 3600}
a, t = act("failed", {"run": run(), "limit": soon}, {"count": A.LIMIT}, text=said)
ok(a == "wait" and "reset" in t, "at a limit with a known reset the manager waits, whatever its count")
ok(act("failed", {"run": run(), "limit": {"resets": time.time() - 3600}}, {"count": A.LIMIT}, text=said)[0] == "continue", "...and continues by itself after the reset")
ok(act("failed", {"run": run(), "limit": {"resets": time.time() - 3600}, "online": False}, text=said)[0] == "wait", "...once the service can be reached")
ok(act("done", {"run": run(), "new_pdfs": 3, "blocked_until": time.time() + 600})[0] == "wait", "no session is started while the plan's window is full")
ok(act("done", {"run": run(), "new_pdfs": 3, "blocked_until": time.time() + 600, "provider": "gemini"})[0] == "continue", "...which does not concern Gemini")
end = time.mktime((2026, 12, 13, 17, 21, 44, 0, 0, -1))
ok(A.reset_from_text(said, end) == time.mktime((2026, 12, 13, 19, 20, 0, 0, 0, -1)), "the reset time is read from the message when the log has no usage report")
ok(A.reset_from_text("You've hit your weekly limit \u00b7 resets 7pm", end) is None, "...but not for a weekly limit, whose message names no day here")
print(f"automatic continuation checks: all {n} passed")
