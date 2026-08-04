"""LeaFS layer-4 synthesis executors. One interface, three backends.

  synthesize_inline_B   (default) — returns a dict describing an
    additionalContext blob for the hook to emit; Claude-in-session does the
    actual schema induction. The hook itself performs NO LLM call.
  synthesize_proposal_A  — returns a proposal dict for _proposals.yaml
    (human runs the synthesis in a session).
  synthesize_api_C       — calls an LLM via subprocess; parses JSON.

All return dicts; never raise (callers wrap, but these are defensive too).
"""

import json
import subprocess
from datetime import datetime


def _cluster_summaries(cluster, texts: dict) -> str:
    """Render the cluster's instances as a bulleted summary for the prompt."""
    lines = []
    for lid in cluster.instance_ids:
        t = texts.get(str(lid), {})
        rule = (t.get("rule") or "")[:200]
        why = (t.get("why") or "")[:120]
        lines.append(f"- [{lid}] rule: {rule} | why: {why}")
    return "\n".join(lines)


def synthesize_inline_B(cluster, prompt: str, texts: dict) -> dict:
    """Executor B (default). Produce the additionalContext text the hook emits.

    The prompt's {cluster_summaries} placeholder is filled here. Returns a dict
    the hook serializes. Never raises.
    """
    try:
        summaries = _cluster_summaries(cluster, texts)
        filled = prompt.replace("{cluster_summaries}", summaries) if "{cluster_summaries}" in prompt else prompt + "\n\n" + summaries
        return {
            "executor": "B",
            "additionalContext": (
                "LeaFS layer-4: a candidate mental-model cluster was detected "
                f"({cluster.distinct_domains} domains, trigger={cluster.trigger}). "
                "Run structural alignment and return a mental-model JSON, then it "
                "will be captured into mental_models.yaml.\n\n" + filled
            ),
        }
    except Exception as e:
        return {"executor": "B", "additionalContext": "", "error": str(e)}


def synthesize_proposal_A(cluster, prompt: str, texts: dict, now=None) -> dict:
    """Executor A. Return a proposal dict for _proposals.yaml (human synthesizes)."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    summaries = _cluster_summaries(cluster, texts)
    prefilled = prompt.replace("{cluster_summaries}", summaries) if "{cluster_summaries}" in prompt else prompt
    return {
        "type": "mental-model",
        "ids": list(cluster.instance_ids),
        "reason": f"candidate mental-model cluster ({cluster.distinct_domains} domains, "
                  f"{cluster.trigger}) — awaiting human synthesis",
        "proposal": {
            "action": "synthesize_mental_model",
            "trigger": cluster.trigger,
            "domains": cluster.domains,
            "prefilled_prompt": prefilled,
        },
        "severity": "info",
        "created": today,
    }


def synthesize_api_C(cluster, texts: dict, api_command: str, api_timeout: int = 60) -> dict:
    """Executor C. Call an LLM via subprocess; parse JSON. Swallows all failure."""
    try:
        summaries = _cluster_summaries(cluster, texts)
        payload = (
            "Extract a transferable mental model from these lessons (return JSON "
            "{name, relational_skeleton, defense, tell_signals} or {name: null}):\n\n"
            + summaries
        )
        cmd = api_command.split() if isinstance(api_command, str) else api_command
        full = cmd + [payload]
        result = subprocess.run(full, capture_output=True, text=True, timeout=api_timeout)
        if result.returncode != 0:
            return {"executor": "C", "model": None,
                    "error": f"subprocess exit {result.returncode}: {result.stderr[:200]}"}
        # Tolerantly extract the first JSON object from stdout
        out = result.stdout.strip()
        try:
            model = json.loads(out)
        except json.JSONDecodeError:
            start = out.find("{")
            end = out.rfind("}")
            if start == -1 or end == -1 or end <= start:
                return {"executor": "C", "model": None, "error": "no JSON in stdout"}
            model = json.loads(out[start:end + 1])
        return {"executor": "C", "model": model}
    except Exception as e:
        return {"executor": "C", "model": None, "error": str(e)}
