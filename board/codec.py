"""Decode a posted Lab Report and repair it into a safe, complete record. Never raises on bad input."""
from __future__ import annotations
import base64, json, re, unicodedata, zlib

MEETINGS = (1, 3, 5, 7, 9, 11, 13)
LIMITS = dict(team=40, members=160, project=120, track=20, date=20, goal=140, link=200, was=240,
              now=240, problem=110, action=140, step=80, answer=40, share=210, question=170,
              task=70, who=40, when=20, name=24, dwho=24, dtext=90, dwhy=110)


class PostError(Exception):
    """A post that cannot be read at all. The message is shown to the student."""


def _b64(s: str) -> bytes:
    s = re.sub(r"[^A-Za-z0-9_\-+/]", "", s or "")
    s = s.replace("+", "-").replace("/", "_")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def decode(payload: str) -> dict:
    """payload: 'z.' + base64url(deflate-raw(JSON)) or 'j.' + base64url(JSON)."""
    payload = (payload or "").strip()
    j = payload.find("{")
    if j >= 0 and payload.rstrip().rstrip(";").endswith("}"):  # raw DATA JSON or a pasted "const DATA = {...};"
        txt = payload[j:payload.rstrip().rstrip(";").rfind("}") + 1]
        for attempt in (txt, re.sub(r"([{,]\s*)([A-Za-z_]\w*)\s*:", r'\1"\2":', txt)):
            try:
                obj = json.loads(attempt)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
        raise PostError("This text could not be read. Copy the whole code again.")
    m = re.search(r"[?&]post=([^&#\s]+)", payload)  # a whole pasted link
    if m:
        payload = m.group(1)
    if "." not in payload[:3]:
        raise PostError("This code is incomplete. Copy the whole code again.")
    kind, body = payload.split(".", 1)
    try:
        raw = _b64(body)
        if kind == "z":
            raw = zlib.decompress(raw, -15)
        elif kind != "j":
            raise ValueError(kind)
        obj = json.loads(raw.decode("utf-8"))
    except Exception:
        raise PostError("This code is incomplete. Copy the whole code again.")
    if not isinstance(obj, dict):
        raise PostError("This code is incomplete. Copy the whole code again.")
    return obj


def _t(x, n: int) -> str:
    if x is None or isinstance(x, (dict, list)):
        return ""
    s = unicodedata.normalize("NFC", str(x))
    s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", s).replace("\n", " ").strip()
    s = re.sub(r"\s+", " ", s)
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _l(x, n: int) -> list:
    return [i for i in x if isinstance(i, dict)][:n] if isinstance(x, list) else []


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\bteam\b", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)[:40] or "team"


def _enum(x, allowed: dict, default: str) -> str:
    k = re.sub(r"[^a-z ]", "", str(x or "").lower()).strip()
    return allowed.get(k, default)


STATUS = {"done": "done", "partly": "partly", "partial": "partly", "partially": "partly", "not done": "not done",
          "notdone": "not done", "no": "not done", "open": "not done"}
STATE = {"solved": "solved", "done": "solved", "partly": "partly", "partial": "partly", "open": "open"}
LOOP_WHAT = {"plan", "review", "idea", "risk", "question", "step", "check", "conflict", "handover", "decision"}
LOOP_D = {"build", "change", "no", "ask", "team", "open", "pass", "fail", "noted"}
KIND = {"did": "did", "built": "did", "checked": "checked", "check": "checked", "asked": "asked", "ask": "asked"}


def clean(d: dict) -> dict:
    """Repair any DATA object into the shape the board renders. Missing parts become empty."""
    L = LIMITS
    try:
        meeting = int(str(d.get("meeting", "")).strip().split()[0])
    except Exception:
        meeting = 0
    try:
        team_no = int(str(d.get("teamNo", "")).strip().lstrip("#").split()[0])
    except Exception:
        team_no = 0
    out = dict(
        teamNo=team_no if 0 < team_no < 30 else 0,
        team=_t(d.get("team"), L["team"]) or "Unnamed team",
        members=_t(d.get("members"), L["members"]),
        project=_t(d.get("project"), L["project"]),
        track=_t(d.get("track"), L["track"]),
        meeting=meeting if meeting in MEETINGS else 0,
        date=_t(d.get("date"), L["date"]),
        aiOff=bool(d.get("aiOff")) if not isinstance(d.get("aiOff"), str) else d.get("aiOff").lower() == "true",
        goal=_t(d.get("goal"), L["goal"]),
        link=_t(d.get("link"), L["link"]),
        status=_enum(d.get("status"), STATUS, "partly"),
        was=_t(d.get("was"), L["was"]),
        now=_t(d.get("now"), L["now"]),
        share=_t(d.get("share"), L["share"]),
        question=_t(d.get("question"), L["question"]),
        challenges=[], people=[], next=[], loop=[], decisions=[],
    )
    for c in _l(d.get("challenges"), 4):
        p = _t(c.get("problem"), L["problem"])
        if p:
            out["challenges"].append(dict(problem=p, action=_t(c.get("action"), L["action"]),
                                          state=_enum(c.get("state"), STATE, "open")))
    for p in _l(d.get("people"), 8):
        steps = []
        for s in _l(p.get("steps"), 5):
            tx = _t(s.get("text"), L["step"])
            if tx:
                steps.append(dict(kind=_enum(s.get("kind"), KIND, "did"), ai=bool(s.get("ai")) and not out["aiOff"],
                                  text=tx, answer=_t(s.get("answer"), L["answer"])))
        nm = _t(p.get("name"), L["name"])
        if nm and steps:
            out["people"].append(dict(name=nm, steps=steps))
    for n in _l(d.get("next"), 4):
        tk = _t(n.get("task"), L["task"])
        if tk:
            out["next"].append(dict(task=tk, who=_t(n.get("who"), L["who"]), when=_t(n.get("when"), L["when"])))
    for x in _l(d.get("decisions"), 4):
        tx = _t(x.get("text"), L["dtext"])
        if tx:
            out["decisions"].append(dict(who=_t(x.get("who"), L["dwho"]), text=tx, why=_t(x.get("why"), L["dwhy"])))
    for e in _l(d.get("loop"), 40):
        tm = re.sub(r"\s", "", str(e.get("t", "")))
        m = re.match(r"^(\d{1,2}):?(\d{2})$", tm)
        who = _t(e.get("who"), L["name"])
        what = re.sub(r"[^a-z]", "", str(e.get("what", "")).lower())
        if m and who and what in LOOP_WHAT and 14 <= int(m.group(1)) <= 18 and int(m.group(2)) < 60:
            dd = re.sub(r"[^a-z]", "", str(e.get("d", "")).lower())
            out["loop"].append(dict(t=f"{int(m.group(1)):02d}:{m.group(2)}", who=who, what=what, d=dd if dd in LOOP_D else ""))
    if out["link"] and not re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?$", out["link"], re.I):
        out["link"] = ""
    out["slug"] = f"team{out['teamNo']:02d}" if out["teamNo"] else slug(out["team"])
    return out


def encode(d: dict) -> str:
    """The same encoding the report's button uses (for tests and demo data)."""
    raw = json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode()
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    z = c.compress(raw) + c.flush()
    return "z." + base64.urlsafe_b64encode(z).decode().rstrip("=")
