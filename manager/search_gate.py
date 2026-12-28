#!/usr/bin/env python3
"""One pace for all sessions that search PubMed or Crossref at the same time.

Every unattended session starts its own copy of the two search servers, and none of the copies
knows of the others: ten sessions together ask the databases ten times as fast, and the databases
then refuse requests ("429"). This program stands between a session and its search server. It
passes every message on unchanged; only a search or a lookup waits for its turn, and the turns are
shared by all sessions of this Mac through a small file. A request the database refused because of
its limit is asked again after a pause, instead of being handed to the session as a failed search.

The manager's own search server (search_server.py) uses only the turns (Turns). The program below
serves a manager that was started before that server existed and still runs.

    python3 search_gate.py <pubmed-search|crossref-search> <command> [arguments of the search server]
"""
import fcntl, json, os, re, signal, stat, subprocess, sys, threading, time

GAP = {"pubmed-search": 0.4, "crossref-search": 1.0}     # seconds between two calls, over all sessions
PAUSES = (5, 15, 40, 90)                                 # seconds before a refused call is asked again
# the words of a refusal; PubMed's own refusal is no XML, which its search server reports as a parse error
LIMITED = re.compile(r"\b429\b|too many requests|rate limit|Non-whitespace before first tag", re.I)
FAILURE = re.compile(r"^\s*(?:Error\b|PubMed search failed|Failed to get)", re.I)


def shared_folder():
    """A folder of this user that every session can write to, also one inside a sandbox."""
    d = os.environ.get("EFLM_SEARCH_GATE") or f"/private/tmp/eflm-search-gate-{os.getuid()}"
    os.makedirs(d, mode=0o700, exist_ok=True)
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise OSError(f"{d} does not belong to this user")
    return d


class Turns:
    """The time of the next free turn, in a file that is locked while it is read and changed."""

    def __init__(self, name, gap):
        self.path, self.gap = os.path.join(shared_folder(), re.sub(r"[^\w\-]", "_", name)), gap

    def _change(self, new_value):
        with open(self.path, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.seek(0)
            try:
                due = float(fh.read())
            except ValueError:
                due = 0.0
            now = time.time()
            if due > now + 600:                          # the clock was set back: do not wait for hours
                due = now
            due, answer = new_value(due, now)
            fh.seek(0)
            fh.truncate()
            fh.write(repr(due))
        return answer

    def wait(self):
        """Take the next turn and wait for it."""
        delay = self._change(lambda due, now: (max(due, now) + self.gap, max(due, now) - now))
        if delay > 0:
            time.sleep(delay)

    def pause(self, seconds):
        """The database refused a call: nobody asks for this long."""
        self._change(lambda due, now: (max(due, now + seconds), None))


def refused(message):
    """Whether this answer of the search server says that the database's limit was reached."""
    if "error" in message:
        return bool(LIMITED.search(str((message.get("error") or {}).get("message", ""))))
    result = message.get("result") or {}
    text = " ".join(str(c.get("text", "")) for c in result.get("content") or [] if isinstance(c, dict))
    return (bool(result.get("isError")) or (len(text) < 500 and bool(FAILURE.match(text)))) and bool(LIMITED.search(text))


def main(argv):
    if len(argv) < 3:
        sys.exit("search_gate: usage: search_gate.py <name> <command> [arguments]")
    name, cmd = argv[1], argv[2:]
    turns = Turns(name, float(os.environ.get("EFLM_SEARCH_GAP") or GAP.get(name, 1.0)))
    pauses = [float(x) for x in os.environ["EFLM_SEARCH_PAUSES"].split(",")] if os.environ.get("EFLM_SEARCH_PAUSES") else PAUSES
    server = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    signal.signal(signal.SIGTERM, lambda *_: (server.terminate(), sys.exit(0)))
    waiting, lock, out_lock = {}, threading.Lock(), threading.Lock()     # request id -> [line, times asked]

    def to_server(line):
        with lock:
            try:
                server.stdin.write(line)
                server.stdin.flush()
            except (BrokenPipeError, ValueError, OSError):
                pass

    def ask(line, pause=0.0):
        if pause:
            turns.pause(pause)
        turns.wait()
        to_server(line)

    def answers():
        for line in server.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                sys.stderr.buffer.write(line)            # a server's own note is no message of the protocol
                continue
            entry = waiting.get(json.dumps(message.get("id"))) if isinstance(message, dict) and "method" not in message else None
            if entry and refused(message) and entry[1] < len(pauses):
                pause = pauses[entry[1]]
                entry[1] += 1
                threading.Thread(target=ask, args=(entry[0], pause), daemon=True).start()
                continue
            if entry:
                waiting.pop(json.dumps(message.get("id")), None)
            with out_lock:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
        os._exit(server.wait() or 0)                     # the search server ended: so does the gate

    threading.Thread(target=answers, daemon=True).start()
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
        except ValueError:
            message = None
        if isinstance(message, dict) and message.get("method") == "tools/call" and "id" in message:
            waiting[json.dumps(message["id"])] = [line, 0]
            threading.Thread(target=ask, args=(line,), daemon=True).start()
        else:
            to_server(line)
    server.stdin.close()                                 # the session ended
    try:
        server.wait(5)
    except subprocess.TimeoutExpired:
        server.terminate()


if __name__ == "__main__":
    main(sys.argv)
