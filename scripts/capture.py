#!/usr/bin/env python3
"""
LeaFS — Capture Hook: detect corrections, preferences, and explicit markers.

Reads JSON from stdin, extracts the user prompt, detects learning patterns,
distills them into actionable rules with scope granularity, and writes to
pending.yaml in the appropriate tier.

Never crashes — all code wrapped in try/except, exits 0.
"""

import json
import os
import re
import sys
import time

# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.storage import (
    detect_tags,
    detect_scope,
    load_pending,
    save_pending,
    ensure_dir,
    global_learnings_dir,
    project_learnings_dir,
)
from lib.lifecycle import classify_lesson_class, make_provisional

# ---------------------------------------------------------------------------
# Pattern definitions
# ---------------------------------------------------------------------------

CORRECTION_PATTERNS = [
    (re.compile(r"\bno\b.{0,10}\b(?:don'?t|wrong|not|should|meant)\b", re.I), 0.85),
    (re.compile(r"\bnot like that\b|\bnot what i\b|\bnot how it\b", re.I), 0.80),
    (re.compile(r"\bdon'?t (?:do|use|write|add|create|put)\b", re.I), 0.80),
    (re.compile(r"\bstop (?:doing|using|adding)\b", re.I), 0.80),
    (re.compile(r"\binstead of\b", re.I), 0.75),
    (re.compile(r"\bthe (?:bug|issue|problem) (?:is|was)\b", re.I), 0.70),
    (re.compile(r"\b(?:fix|fixing|fixed) (?:the|this) (?:bug|error|issue)\b", re.I), 0.70),
    (re.compile(r"\b(?:that|this) (?:should|must|needs?) (?:be|use|have)\b", re.I), 0.75),
    (re.compile(r"\bi (?:wanted|meant|expected)\b.{0,20}\bnot\b", re.I), 0.80),
    (re.compile(r"\bwrong(?:ly)?\b", re.I), 0.65),
    (re.compile(r"\bincorrect(?:ly)?\b", re.I), 0.65),
    (re.compile(r"\bdoesn'?t (?:work|match|belong)\b", re.I), 0.70),
    (re.compile(r"\bbut it (?:should|needs)\b|\bi want\b", re.I), 0.70),
    (re.compile(r"\bI want (?:you |it )?to\b", re.I), 0.70),
    (re.compile(r"\bcan you (?:please )?(?:use|try|switch to)\b", re.I), 0.70),
    (re.compile(r"\bmake it\b.{0,15}\binstead\b", re.I), 0.75),
    (re.compile(r"\bI'?d (?:rather|prefer)\b", re.I), 0.80),
    (re.compile(r"\bthat'?s not (?:right|correct|what I wanted)\b", re.I), 0.80),
]

POSITIVE_PATTERNS = [
    (re.compile(r"\byes (?:exactly|perfect|correct|right)\b", re.I), 0.85),
    (re.compile(r"\bperfect\b", re.I), 0.70),
    (re.compile(r"\bkeep (?:doing|that up)\b", re.I), 0.80),
    (re.compile(r"\b(?:that|this) is (?:right|correct|good)\b", re.I), 0.75),
    (re.compile(r"\b(?:that|this) was (?:right|correct|good)\b", re.I), 0.75),
    (re.compile(r"\bgood (?:catch|find)\b", re.I), 0.80),
    (re.compile(r"\b(?:that'?s|that is|this is) (?:exactly|just) (?:right|what I (?:need|wanted))\b", re.I), 0.85),
    (re.compile(r"\blooks? good\b", re.I), 0.65),
    (re.compile(r"\b(?:shipped?|merged?)\b", re.I), 0.75),
]

EXPLICIT_PATTERNS = [
    (re.compile(r"\bremember\s*:\s*", re.I), 0.95),
    (re.compile(r"\bnote\s*:\s*", re.I), 0.90),
    (re.compile(r"\bfor (?:next time|future)\s*:\s*", re.I), 0.90),
]

EXCLUDE_PATTERNS = [
    re.compile(r"^\s*(?:how|what|why|when|where|can|does|is|are)\b", re.I),
    re.compile(r"\?"),
]

FILE_PATH_RE = re.compile(
    r'(?:^|[\s"\'])'
    r'((?:[\w.-]+/)*[\w.-]+\.(?:py|ts|tsx|js|jsx|yaml|yml|json|md|sql|toml|css|html))'
    r'(?::?\d+)?'
    r'(?:[\s"\']|$)'
)

# ---------------------------------------------------------------------------
# Rule extraction — distill raw correction into actionable rule
# ---------------------------------------------------------------------------

RULE_EXTRACTORS = [
    # "no don't use X, use Y" → "Use Y instead of X"
    (re.compile(
        r"(?:no|don'?t|stop)\s+(?:use|using|do|doing|write|writing|add|adding)\s+(.+?),\s*(?:use|try|do|write|put)\s+(.+)",
        re.I
    ), lambda m: f"Use {m.group(2).strip()} instead of {m.group(1).strip()}"),

    # "instead of X, do Y" → "Do Y instead of X"
    (re.compile(
        r"instead of\s+(.+?),?\s*(?:use|do|try|write|put)\s+(.+)",
        re.I
    ), lambda m: f"Use {m.group(2).strip()} instead of {m.group(1).strip()}"),

    # "X should be/use Y" → "X should be/use Y"
    (re.compile(
        r"(?:that|this|it)\s+(?:should|must|needs?\s+to)\s+(?:be|use|have|return)\s+(.+)",
        re.I
    ), lambda m: f"Should {m.group(1).strip()}"),

    # "remember: X" → "X"
    (re.compile(
        r"(?:remember|note|for\s+(?:next\s+time|future))\s*:\s*(.+)",
        re.I
    ), lambda m: m.group(1).strip()),

    # "I meant X" / "I wanted X" → "Use X"
    (re.compile(
        r"i\s+(?:meant|wanted|expected)\s+(.+?)(?:\s+not\b|\s*$)",
        re.I
    ), lambda m: f"Use {m.group(1).strip()}"),

    # "the bug/problem/issue is/was X" → "Fix: X"
    (re.compile(
        r"the\s+(?:bug|issue|problem)\s+(?:is|was)\s+(.+)",
        re.I
    ), lambda m: f"Known issue: {m.group(1).strip()}"),

    # "don't X" → "Don't X"
    (re.compile(
        r"don'?t\s+(?:do|use|write|add|create|put)\s+(.+)",
        re.I
    ), lambda m: f"Don't {m.group(1).strip()}"),

    # "keep doing X" → "Continue doing X"
    (re.compile(
        r"keep\s+(doing|that up)\b(.*)",
        re.I
    ), lambda m: f"Continue {m.group(1).strip()}" + (f" {m.group(2).strip()}" if m.group(2).strip() else "")),
]


def _infer_language_framework(file_paths, tags):
    """Best-effort language/framework guess from file extensions + tags.

    Returns a string ("python", "typescript", "rust", ...) or None.
    Used only to populate session_meta.language_framework at capture time.
    """
    ext_map = {
        ".py": "python", ".ts": "typescript", ".tsx": "typescript",
        ".js": "javascript", ".jsx": "javascript", ".rs": "rust",
        ".go": "go", ".rb": "ruby", ".java": "java", ".kt": "kotlin",
        ".swift": "swift", ".tf": "terraform", ".sh": "shell",
    }
    for fp in file_paths or []:
        _, ext = os.path.splitext(fp)
        if ext in ext_map:
            return ext_map[ext]
    tag_map = {"frontend": "typescript", "backend": "python",
               "database": "sql", "infra": "terraform", "testing": "python"}
    for t in tags or []:
        if t in tag_map:
            return tag_map[t]
    return None


def steps_state_file():
    return os.path.join(global_learnings_dir(), ".session_steps.json")


def _attribute_failure(text):
    """Attribute this correction to the most recent session step + classify.

    Returns (category, step_index). Best-effort; never raises.
    """
    from scripts.lib.attribution import classify_failure_step
    try:
        category = classify_failure_step(text)
    except Exception:
        category = None
    step_index = None
    try:
        import json as _json
        with open(steps_state_file()) as f:
            steps = _json.load(f)
        if isinstance(steps, list) and steps:
            last = steps[-1]
            step_index = last.get("step_index")
            # Clear the log — steps have been consumed by this attribution
            with open(steps_state_file(), "w") as f:
                _json.dump([], f)
    except Exception:
        pass
    return category, step_index


def extract_rule(text):
    """Distill raw user text into an actionable rule.

    Returns (rule, raw_context) where rule is the actionable statement
    and raw_context is the original text for reference.
    """
    cleaned = " ".join(text.strip().split())

    for pattern, formatter in RULE_EXTRACTORS:
        match = pattern.search(cleaned)
        if match:
            try:
                rule = formatter(match)
                if rule and len(rule) > 5:
                    return rule, cleaned
            except (IndexError, AttributeError):
                continue

    # Fallback: use cleaned text as-is (better than raw)
    return cleaned, cleaned

# ---------------------------------------------------------------------------
# Learning type classification
# ---------------------------------------------------------------------------

def classify_learning(text, category):
    """Classify what TYPE of learning this is.

    Returns one of: "preference", "bugfix", "pattern", "reinforcement"
    """
    text_lower = text.lower()

    if category == "positive":
        return "reinforcement"

    # Bug-related keywords
    bug_keywords = ["bug", "error", "fix", "crash", "fail", "broken", "issue", "problem",
                    "traceback", "exception", "doesn't work", "not working", "wrong"]
    if any(kw in text_lower for kw in bug_keywords):
        return "bugfix"

    # Preference keywords — user expressing how they want things done
    pref_keywords = ["should", "must", "i want", "i prefer", "don't use", "don't do",
                     "instead of", "use x instead", "always use", "never use", "i like",
                     "i'd rather", "keep doing", "stop doing", "i meant", "i wanted",
                     "don't use", "use the"]
    if any(kw in text_lower for kw in pref_keywords):
        return "preference"

    return "pattern"

# ---------------------------------------------------------------------------
# Scope detail extraction
# ---------------------------------------------------------------------------

def detect_scope_detail(text, file_paths, project_root=None):
    """Determine granular scope — project-wide, specific module, or specific file.

    Returns scope_detail string like:
    - "project-wide" — no specific file/module mentioned
    - "backend/auth" — specific module/directory
    - "backend/app/api/routes.py" — specific file
    - "global" — applies across all projects
    """
    scope = detect_scope(text, project_root)

    if scope == "global":
        return "global"

    # If specific file mentioned, scope to that file
    if file_paths:
        primary = file_paths[0]
        # Extract module from file path (e.g., "backend/app/api/routes.py" → "backend/app/api")
        parts = primary.rsplit("/", 1)
        if len(parts) == 2 and "/" in parts[0]:
            module = parts[0]
            return f"{module} ({os.path.basename(primary)})"
        return primary

    # Try to extract module from text
    text_lower = text.lower()
    module_indicators = [
        "auth", "api", "database", "frontend", "backend", "models",
        "views", "routes", "components", "hooks", "services", "utils",
        "middleware", "config", "tests", "migrations", "templates",
    ]
    for mod in module_indicators:
        if re.search(rf"\b{mod}\b", text_lower):
            return mod

    return "project-wide"

# ---------------------------------------------------------------------------
# Debounce
# ---------------------------------------------------------------------------

DEBOUNCE_SECONDS = 10


def _debounce_file():
    return os.path.join(os.path.expanduser("~"), ".claude", "learnings", ".last_capture")


def _check_debounce():
    try:
        marker = _debounce_file()
        if os.path.exists(marker):
            with open(marker, "r") as f:
                last = float(f.read().strip())
            if time.time() - last < DEBOUNCE_SECONDS:
                return True
    except (OSError, ValueError):
        pass
    return False


def _stamp_debounce():
    try:
        marker = _debounce_file()
        ensure_dir(os.path.dirname(marker))
        with open(marker, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass

# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def _is_excluded(text):
    for pat in EXCLUDE_PATTERNS:
        if pat.search(text):
            return True
    return False


def _extract_file_paths(text):
    return FILE_PATH_RE.findall(text)


def detect(text):
    """Analyze text for learning patterns.

    Returns (category, confidence, matched_text) or None.
    """
    text = text.strip()
    if not text or _is_excluded(text):
        return None

    for pat, conf in EXPLICIT_PATTERNS:
        if pat.search(text):
            return ("explicit", conf, text)

    best_corr = None
    for pat, conf in CORRECTION_PATTERNS:
        if pat.search(text):
            if best_corr is None or conf > best_corr[1]:
                best_corr = ("correction", conf, text)

    best_pos = None
    for pat, conf in POSITIVE_PATTERNS:
        if pat.search(text):
            if best_pos is None or conf > best_pos[1]:
                best_pos = ("positive", conf, text)

    if best_corr and best_pos:
        return best_corr if best_corr[1] >= best_pos[1] else best_pos
    if best_corr:
        return best_corr
    if best_pos:
        return best_pos

    return None

# ---------------------------------------------------------------------------
# Learning persistence
# ---------------------------------------------------------------------------

def _format_preview(text, max_len=60):
    clean = " ".join(text.split())
    if len(clean) > max_len:
        return clean[:max_len - 3] + "..."
    return clean


def _write_learning(category, confidence, text, file_paths):
    """Write the detected learning to pending.yaml."""
    from datetime import datetime, timezone

    cwd = os.environ.get("PWD", "")
    scope = detect_scope(text, project_root=cwd if cwd else None)

    if scope == "project" and cwd:
        tier_dir = project_learnings_dir(cwd)
        if tier_dir is None:
            tier_dir = global_learnings_dir()
            scope = "global"
    else:
        tier_dir = global_learnings_dir()

    ensure_dir(tier_dir)

    # Extract actionable rule from raw text
    rule, raw_context = extract_rule(text)

    # Classify learning type
    learning_type = classify_learning(text, category)

    # Detect granular scope
    scope_detail = detect_scope_detail(text, file_paths, cwd if cwd else None)

    # Detect tags
    tags = detect_tags(file_paths=file_paths or None, text=text)

    # Load existing pending
    pending = load_pending(tier_dir)

    # Build learning entry
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # v4 trajectory: at UserPromptSubmit we only see the user's message, so
    # we populate human_correction + session_meta. task_description,
    # agent_approach, failure_point, failure_type are filled later by
    # Plan 05 attribution (PostToolUse, where agent output is visible).
    project_name = None
    if cwd:
        project_name = os.path.basename(cwd.rstrip("/")) or None
    language_framework = _infer_language_framework(file_paths, tags)

    learning = {
        "rule": rule,
        "why": "",
        "type": learning_type,
        "tags": tags,
        "scope": scope,
        "scope_detail": scope_detail,
        "confidence": round(confidence, 2),
        "created": now,
        "last_used": now,
        "reinforced": 0,
        "raw_context": raw_context,
        # v4 trajectory fields
        "task_description": None,
        "agent_approach": None,
        "failure_point": None,
        "failure_type": None,
        "human_correction": raw_context or text,
        "resolution": None,
        "session_meta": {
            "agent_type": "claude-code",
            "project": project_name,
            "language_framework": language_framework,
            "timestamp": now,
        },
        # v4 staged propagation: newly-captured learnings enter at stage0
        # (provisional). Validation in later sessions promotes them through
        # stage1/2/3 via stages.enforce_stage at consolidate time.
        "stage": "stage0_temporary",
        "validation_history": [],
    }

    if file_paths:
        learning["files"] = file_paths

    # v4 step-level attribution
    try:
        category, step_index = _attribute_failure(text)
        if category is not None:
            learning["failure_step_category"] = category
        else:
            learning.setdefault("failure_step_category", None)
        learning["failure_step_index"] = step_index
    except Exception:
        learning.setdefault("failure_step_category", None)
        learning["failure_step_index"] = None

    # Lifecycle (SIA-derived): classify the lesson (harness/weight/process) and
    # enter the provisional grace period. Validation clears provisional later
    # (feedback agent — Goal B). classify_lesson_class never raises; make_provisional
    # returns a copy with provisional=True + provisional_until = now + grace.
    try:
        learning["lesson_class"] = classify_lesson_class(text)
        learning = make_provisional(learning, now=now)
    except Exception:
        pass

    pending.append(learning)
    save_pending(tier_dir, pending)

    return tier_dir

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        prompt = data.get("prompt") or data.get("message") or ""
        if not prompt:
            return

        if _check_debounce():
            return

        result = detect(prompt)
        if result is None:
            return

        category, confidence, matched_text = result

        file_paths = _extract_file_paths(prompt)

        _stamp_debounce()

        tier_dir = _write_learning(category, confidence, matched_text, file_paths)

        # Quick preview of extracted rule
        rule_preview = _format_preview(matched_text)
        pct = int(confidence * 100)
        print(f"LeaFS captured ({category}, {pct}%): {rule_preview}")

    except Exception:
        pass


if __name__ == "__main__":
    main()
