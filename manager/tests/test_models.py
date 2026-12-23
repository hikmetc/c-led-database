#!/usr/bin/env python3
"""How the manager reads the Claude model ids out of the Claude Code program (server.MODEL_ID)."""
import atexit, os, shutil, sys, tempfile

os.environ["MANAGER_CONFIG_DIR"] = tempfile.mkdtemp()
atexit.register(shutil.rmtree, os.environ["MANAGER_CONFIG_DIR"], True)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import server  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


def ids(blob):
    return sorted({m.decode() for m in server.MODEL_ID.findall(blob)})


# strings as they sit in the program: packed together, with no separator between them
packed = (b"silent_turn_reminderclaude-sonnet-5[1m]claude-sonnet-5-6tier_8_40_cache_read_0_20"
          b"tier_10_50_cache_read_0_25claude-haiku-5-5claude-sonnet-5-5anthropic.claude-opus-4-1-20250805-v1:0c"
          b"\x0f\x02claude-opus-5-5\x00\x0f\x03claude-opus-5-6\x0f\x06claude-opus-4-6\x00"
          b"us.anthropic.claude-opus-5-6May 2026 \"claude-sonnet-4-5-20250929\" claude-opus-4@20250514")
found = ids(packed)
for mid in ("claude-sonnet-5-6", "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5-6",
            "claude-opus-4-6", "claude-sonnet-5", "claude-sonnet-4-5-20250929", "claude-opus-4"):
    ok(mid in found, f"{mid} is found where it runs straight into the next word")
ok(not any(m.startswith("claude-opus-4-1") for m in found), "a Bedrock id (...-20250805-v1:0) is not taken for a model id")
ok("claude-sonnet-5-6t" not in "".join(found) and all(not m.endswith("-") for m in found), "an id ends where the next word begins")
ok(server._model_sort("claude-opus-5-6") < server._model_sort("claude-opus-5-5"), "the newest version comes first")
ok(server._model_label("claude-opus-5-6") == "Opus 5.6", "a model id gets its plain name")
# the concept of a new cause becomes part of a web address
known = {"collection_tube", "Venous stasis"}
ok(server.IA.concept_id("Hematocrit / hemoglobin concentration", known) == "hematocrit_hemoglobin_concentration", "a new concept is filed in the plain form")
ok(server.IA.concept_id("Venous stasis", known) == "Venous stasis" and server.IA.concept_id("venous stasis", known) == "Venous stasis", "a concept in use keeps the way it is written, so the cause is linked with it")
ok(server.IA.concept_id("Collection tube", known) == "collection_tube", "another spelling of a concept in use is that concept")
print(f"model ids: {n} checks passed")
