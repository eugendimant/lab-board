"""AI synthesis across one meeting's reports: common threads and teams that should talk.

Grounded: the model sees only the posted reports. Every item must quote each team verbatim, and an item
whose quote is not found in that team's report is dropped. With no key or any failure the result is None
and the board shows nothing, never a guess."""
from __future__ import annotations
import hashlib, json, re, urllib.request
from datetime import datetime, timezone

FIELDS = ("goal", "now", "share", "question")


def corpus(post: dict) -> str:
    parts = [post.get(f, "") for f in FIELDS]
    for c in post.get("challenges", []):
        parts += [c.get("problem", ""), c.get("action", "")]
    for n in post.get("next", []):
        parts.append(n.get("task", ""))
    for p in post.get("people", []):
        parts += [s.get("text", "") for s in p.get("steps", [])]
    return " \n".join(x for x in parts if x)


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", re.sub(r"[^\w%'.= ]", " ", s)).strip()


def fingerprint(posts: list[dict]) -> str:
    return hashlib.sha256(json.dumps([corpus(p) + p["slug"] for p in sorted(posts, key=lambda p: p["slug"])]).encode()).hexdigest()[:16]


PROMPT = """You read the Lab Reports that student teams in a university seminar on applied behavioral science and AI posted at the end of one 60-minute lab hour. Teams work on Research, Business or Educational projects.

Return JSON only, in this shape:
{"threads": [{"title": "...", "line": "...", "quotes": [{"team": "ID", "text": "..."}]}],
 "pairs": [{"a": "ID", "b": "ID", "why": "...", "qa": "...", "qb": "..."}]}

threads: at most 3 patterns that appear in two or more teams' reports (a shared problem, a shared fix, a shared open question). title: at most 6 words. line: one sentence, at most 22 words, saying what the teams have in common. quotes: one quote per team involved.
pairs: at most 3 pairs where one team's open or partly solved problem matches something the other team solved, built or learned today. why: one sentence, at most 22 words, naming what team b can show team a. qa quotes team a's problem, qb quotes team b's solution.

Rules:
- Every quote is copied character for character from that team's report text below, 4 to 20 words long. Never paraphrase inside a quote.
- Use only what the reports say. No outside facts, no advice, no grades, no ranking, no praise words.
- Plain words. No semicolons, no dashes as punctuation.
- In title, line and why, refer to teams by their name (shown in brackets after the ID), never by the ID.
- Pair teams only when team b's work today would directly help team a with that exact problem. A loose topical link is not enough.
- If nothing genuinely connects, return fewer items or empty lists.

Reports:
"""


def _call_gemini(key: str, model: str, text: str) -> dict:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
    r = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=60) as f:
        res = json.loads(f.read().decode())
    out = res["candidates"][0]["content"]["parts"][0]["text"]
    out = out[out.find("{"): out.rfind("}") + 1]
    return json.loads(out)


def verify(raw: dict, posts: list[dict]) -> dict:
    """Keep only items whose every quote occurs verbatim (after whitespace and punctuation folding)."""
    src = {p["slug"]: _norm(corpus(p)) for p in posts}
    names = {p["slug"]: p["team"] for p in posts}

    def ok(team, q):
        q = _norm(str(q or ""))
        return team in src and len(q.split()) >= 3 and q in src[team]

    threads, pairs = [], []
    for t in (raw.get("threads") or [])[:3]:
        qs = [q for q in (t.get("quotes") or []) if isinstance(q, dict) and ok(q.get("team"), q.get("text"))]
        seen = {q["team"] for q in qs}
        if len(seen) >= 2 and t.get("title") and t.get("line"):
            threads.append(dict(title=str(t["title"])[:60], line=str(t["line"])[:200],
                                quotes=[dict(team=q["team"], name=names[q["team"]], text=str(q["text"])[:200]) for q in qs][:4]))
    for p in (raw.get("pairs") or [])[:3]:
        a, b = p.get("a"), p.get("b")
        if a != b and ok(a, p.get("qa")) and ok(b, p.get("qb")) and p.get("why"):
            pairs.append(dict(a=a, b=b, an=names[a], bn=names[b], why=str(p["why"])[:200],
                              qa=str(p["qa"])[:200], qb=str(p["qb"])[:200]))
    return dict(threads=threads, pairs=pairs)


def synthesize(posts: list[dict], key: str, model: str) -> dict | None:
    if not key or len(posts) < 2:
        return None
    text = PROMPT + "\n\n".join(f"ID {p['slug']} ({p['team']}, {p.get('track') or 'track not given'}):\n{corpus(p)}" for p in posts)
    models = list(dict.fromkeys([m for m in (model, "gemini-flash-latest", "gemini-2.5-flash") if m]))
    for attempt, model in enumerate(models + models[:1]):
        try:
            res = verify(_call_gemini(key, model, text), posts)
            if res["threads"] or res["pairs"]:
                res.update(model=model, at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           n=len(posts), fp=fingerprint(posts))
                return res
        except Exception:
            continue
    return None
