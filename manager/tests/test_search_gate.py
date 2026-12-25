#!/usr/bin/env python3
"""Six sessions searching at once (manager/search_gate.py): a stand-in search server and a stand-in
database that refuses whoever asks too fast. No network."""
import json, os, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import search_gate as G  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


SERVER = '''
import fcntl, json, os, sys, time
log = sys.argv[1]
for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") != "tools/call":
        if "id" in m: print(json.dumps({"id": m["id"], "result": {"echo": m["method"]}}), flush=True)
        continue
    print("Rate limit reached. Waiting 0ms...", flush=True)      # the real server writes such notes between the messages
    q = m["params"]["arguments"]["query"]
    with open(log, "a+") as fh:                                  # the database: two calls closer than 60 ms are too fast
        fcntl.flock(fh, fcntl.LOCK_EX); fh.seek(0); old = fh.read().split(); now = time.time()
        fast = bool(old) and now - float(old[-1]) < 0.06
        fh.write(f"{now}\\n")
    first = q.endswith("!") and not os.path.exists(log + q)
    if first: open(log + q, "w").close()
    text = "Error: Request failed with status code 429" if fast or first else f"Found 429 results for {q}"
    print(json.dumps({"id": m["id"], "result": {"content": [{"type": "text", "text": text}]}}), flush=True)
'''

ok(G.refused({"result": {"content": [{"type": "text", "text": "Error: Request failed with status code 429"}]}}), "Crossref's refusal is recognised")
ok(G.refused({"error": {"message": "PubMed search failed: Non-whitespace before first tag."}}), "PubMed's refusal is recognised")
ok(not G.refused({"result": {"content": [{"type": "text", "text": "Found 429 results for x"}]}}), "a number 429 in a result is no refusal")
ok(not G.refused({"result": {"content": [{"type": "text", "text": "Error: Request failed with status code 404"}]}}), "another error is handed on as it is")

with tempfile.TemporaryDirectory() as top:
    log, server = os.path.join(top, "calls"), os.path.join(top, "server.py")
    open(server, "w").write(SERVER)
    env = dict(os.environ, EFLM_SEARCH_GATE=os.path.join(top, "gate"), EFLM_SEARCH_GAP="0.1", EFLM_SEARCH_PAUSES="0.3,0.3,0.3")
    answers = {}

    def session(k):
        p = subprocess.Popen([sys.executable, os.path.join(HERE, "..", "search_gate.py"), "crossref-search", sys.executable, server, log],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True)
        p.stdin.write(json.dumps({"id": 0, "method": "initialize"}) + "\n")
        for i in range(1, 6):                                    # five calls at the same moment, as a session makes them
            p.stdin.write(json.dumps({"id": i, "method": "tools/call", "params": {"arguments": {"query": f"s{k}q{i}" + ("!" if i == 3 else "")}}}) + "\n")
        p.stdin.flush()
        answers[k] = [json.loads(p.stdout.readline()) for _ in range(6)]
        p.stdin.close()
        answers[k].append(p.wait(10))

    threads = [threading.Thread(target=session, args=(k,)) for k in range(6)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    ok(len(answers) == 6 and all(a[-1] == 0 for a in answers.values()), "every session got all its answers, and its gate ended with it")
    ok(all(a[0] == {"id": 0, "result": {"echo": "initialize"}} for a in answers.values()), "other messages pass at once and unchanged")
    texts = {k: {m["id"]: m["result"]["content"][0]["text"] for m in a[1:-1]} for k, a in answers.items()}
    ok(all(texts[k][i].endswith(f"s{k}q{i}" + ("!" if i == 3 else "")) for k in range(6) for i in range(1, 6)), "each answer went to the session and the call it belongs to, and no refusal reached a session")
    times = sorted(float(x) for x in open(log).read().split())
    ok(len(times) == 36, "30 calls and the 6 refused ones once more, nothing else")
    ok(min(b - a for a, b in zip(times, times[1:])) >= 0.06, "the calls of the six sessions together never came faster than the database allows")
print(f"search pace: {n} checks passed")
