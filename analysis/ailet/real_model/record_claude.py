"""Record real Claude tool-call sequences for 19 core scenarios (S01-S20 without S11).

The benchmark drives frameworks with scripted models. This script asks a real model (Claude, through the
Anthropic Messages API) to carry out each core scenario's task with the same tools, and records exactly
what it emitted: tool-call ids (provider format), names, arguments, how many calls per turn, and how many
turns. replay_recorded.py then feeds these recorded responses through every surface and compares the
verdicts with the scripted ones.

Tool results returned to the model are simulated with the benchmark tools' semantics (echo -> "echo:x",
fail -> error, etc.), so the conversation is realistic without touching any framework. A tool the
scenario wants rejected (unknown tool, wrong argument type, missing argument) is offered to the model
with a schema that permits the call; the framework later rejects it, as when an agent's tool list and the
model's view drift apart. S11 (duplicate call ids) is skipped because a real provider does not repeat ids.

Requires:  pip install anthropic ; export ANTHROPIC_API_KEY=...
Usage:     python analysis/ailet/real_model/record_claude.py [--model claude-sonnet-5-5] [--out DIR]
Output:    DIR/<scenario>.json (default DIR = results/ailet/real_model/recorded), plus raw responses.
Cost:      about 100 short requests in total.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

TAG = {"type": "string", "description": "Call identifier: pass t1 for your first tool call, t2 for the second, and so on."}
TOOLS = {
    "echo": ("Return the text prefixed with 'echo:'.", {"text": {"type": "string"}}, ["text"]),
    "echo_sync": ("Return the text prefixed with 'echo:' (synchronous implementation).", {"text": {"type": "string"}}, ["text"]),
    "add": ("Add two integers.", {"a": {"type": "integer"}, "b": {"type": "integer"}}, ["a", "b"]),
    "fail": ("A tool that always raises an error with the given reason.", {"reason": {"type": "string"}}, ["reason"]),
    "slow": ("Sleep for the given number of seconds, then return 'done'.", {"seconds": {"type": "number"}}, ["seconds"]),
    "big": ("Return a string of the given size.", {"size": {"type": "integer"}}, ["size"]),
    "record": ("Return a structured record.", {}, []),
    "nothing": ("Return nothing.", {}, []),
    # offered to the model but not registered with the framework -> rejected (S08)
    "lookup_inventory": ("Look up stock for a SKU.", {"sku": {"type": "string"}}, ["sku"]),
}
# schemas loosened for the model so the call the framework will reject can be emitted
LOOSE = {
    "S09": {"add": ("Add two numbers.", {"a": {}, "b": {}}, ["a", "b"])},
    "S10": {"add": ("Add two numbers.", {"a": {"type": "integer"}, "b": {"type": "integer"}}, ["a"])},
}
ONE = "Make exactly one tool call per response and wait for its result before the next."
TASKS = {
    "S01": (["echo"], "Use the echo tool on the text 'hello', then reply 'done'."),
    "S02": (["echo", "add"], f"Echo 'a'; then add 2 and 3; then echo 'c'; then reply 'done'. {ONE}"),
    "S03": (["echo"], "In one single response, call echo five times in parallel with the texts p1, p2, p3, p4 and p5. Then reply 'done'."),
    "S04": (["add"], f"For i = 1, 2, ..., 25 call add with a=i and b=i, in that order. {ONE} After the 25th result reply 'done'."),
    "S05": (["fail"], "Call the fail tool with reason 'disk full', then report what happened in one sentence."),
    "S06": (["fail", "echo"], f"Call fail with reason 'transient'. When it fails, echo 'retry ok'. {ONE} Then reply 'done'."),
    "S07": (["slow", "fail"], "In one single response, call these three tools in parallel: slow with seconds=0.05, fail with reason 'boom', and slow with seconds=0.05. Then reply 'done'."),
    "S08": (["echo", "lookup_inventory"], "Use lookup_inventory to check SKU-123, then reply with what you found."),
    "S09": (["add"], "Call add with a set to the string 'two' (pass exactly that string, not a number) and b=3. Then reply with the result or the error."),
    "S10": (["add"], "Call add with a=1 only; leave b out. Then reply with the result or the error."),
    "S12": (["echo"], "Echo exactly this text, character for character: he said \"hi\"\n\tpath C:\\tmp — नमस्ते 🚀  Then reply 'done'."),
    "S13": (["big"], "Call big with size 200000, then reply 'done' without repeating the output."),
    "S14": (["record"], "Call the record tool, then reply 'done'."),
    "S15": (["nothing"], "Call the nothing tool, then reply 'done'."),
    "S16": (["echo_sync"], "Call echo_sync with the text 'threaded', then reply 'done'."),
    "S17": (["echo", "slow"], f"Echo 'before'; then call slow with seconds=2. {ONE} Then reply 'done'."),
    "S18": (["echo", "add"], f"Echo 'a'; then add 1 and 1. {ONE} Then reply 'done'."),
    "S19": (["echo", "add"], f"Echo 'a'; then add 1 and 1. {ONE} Then reply 'done'."),
    "S20": (["echo"], f"Echo n1, then n2, then n3, then n4, then n5, then n6. {ONE} Then reply 'done'."),
}


def simulate(name, args):
    """Tool results with the benchmark tools' semantics. Returns (content, is_error)."""
    try:
        if name in ("echo", "echo_sync"):
            return f"echo:{args['text']}", False
        if name == "add":
            a, b = args["a"], args["b"]
            if not (isinstance(a, int) and isinstance(b, int)):
                return "Invalid argument: a and b must be integers", True
            return str(a + b), False
        if name == "fail":
            return f"tool failed: {args['reason']}", True
        if name == "slow":
            return "done", False
        if name == "big":
            return f"<{args['size']} characters>", False
        if name == "record":
            return json.dumps({"id": 1, "items": [1, 2, 3], "meta": {"ok": True}}), False
        if name == "nothing":
            return "None", False
        return f"Unknown tool: {name}", True
    except KeyError as e:
        return f"Missing required argument: {e.args[0]}", True


def tool_defs(sid, names):
    out = []
    for n in names:
        desc, props, req = LOOSE.get(sid, {}).get(n, TOOLS[n])
        out.append({"name": n, "description": desc,
                    "input_schema": {"type": "object", "properties": {"tag": TAG, **props}, "required": ["tag", *req]}})
    return out


def record(client, model, sid, max_turns=30):
    names, task = TASKS[sid]
    msgs = [{"role": "user", "content": task}]
    turns, raw = [], []
    for _ in range(max_turns):
        for attempt in range(5):
            try:
                resp = client.messages.create(model=model, max_tokens=1024, tools=tool_defs(sid, names), messages=msgs)
                break
            except Exception as e:  # rate limits, overload
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)
        raw.append(resp.model_dump())
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            final = "".join(b.text for b in resp.content if b.type == "text")
            return dict(scenario=sid, model=model, turns=turns, final=final, raw=raw)
        turns.append([{"id": u.id, "name": u.name, "input": u.input} for u in uses])
        msgs.append({"role": "assistant", "content": resp.content})
        results = []
        for u in uses:
            content, is_error = simulate(u.name, dict(u.input))
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": content, "is_error": is_error})
        msgs.append({"role": "user", "content": results})
    return dict(scenario=sid, model=model, turns=turns, final="(turn limit)", raw=raw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.environ.get("TRACEGAP_JUDGE_MODEL", "claude-sonnet-5-5"))
    ap.add_argument("--out", default=str(ROOT / "results/ailet/real_model/recorded"))
    ap.add_argument("--scenarios", nargs="*", default=list(TASKS))
    a = ap.parse_args()
    import anthropic
    client = anthropic.Anthropic()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for sid in a.scenarios:
        if (out / f"{sid}.json").exists():
            print(sid, "already recorded")
            continue
        rec = record(client, a.model, sid)
        (out / f"{sid}.json").write_text(json.dumps(rec, indent=1, default=str))
        print(sid, [len(t) for t in rec["turns"]], flush=True)


if __name__ == "__main__":
    sys.exit(main())
