"""Run: python3 -m pytest -q tests (from bds5880-678/lab-board)."""
import json, random, string, sys, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
from board.codec import decode, clean, encode, PostError, slug
from board.store import MemoryStore
from board import synth as SY

GOOD = dict(team="Nudge Cart", teamNo=2, members="Noah, Emma", project="Default tip", track="Business", meeting=5,
            date="Wed Feb 17", aiOff=False, goal="PLAN.md v2", link="github.com/x/y", status="partly", was="", now="Metric set",
            challenges=[dict(problem="Co-op shares only monthly totals", action="Simulated checkout", state="partly")],
            people=[dict(name="Noah", steps=[dict(kind="checked", text="Checked Zara's 5 questions")])],
            share="Cut generic risks", question="Is a simulated checkout evidence?", next=[dict(task="Build it", who="Felix", when="Mon Feb 22")])


def test_roundtrip():
    p = clean(decode(encode(GOOD)))
    assert p["team"] == "Nudge Cart" and p["slug"] == "team02" and p["meeting"] == 5 and p["people"][0]["steps"][0]["kind"] == "checked"


def test_plain_json_and_pasted_link_and_js_literal():
    assert clean(decode("j." + __import__("base64").urlsafe_b64encode(json.dumps(GOOD).encode()).decode().rstrip("=")))["team"] == "Nudge Cart"
    assert clean(decode("https://x.streamlit.app/?m=5&post=" + encode(GOOD)))["teamNo"] == 2
    assert clean(decode('const DATA = {team: "A", meeting: 3};'))["meeting"] == 3


def test_bad_input_never_crashes():
    rnd = random.Random(1)
    for _ in range(3000):
        junk = "".join(rnd.choice(string.printable) for _ in range(rnd.randint(0, 300)))
        try:
            clean(decode(junk))
        except PostError:
            pass
    for d in [{}, {"people": "x"}, {"challenges": [None, 1, {"problem": None}]}, {"meeting": "five"}, {"team": {"a": 1}},
              {"aiOff": "true", "people": [{"name": "A", "steps": [{"text": "t", "ai": True}]}]}]:
        out = clean(d)
        assert isinstance(out["team"], str) and out["slug"]
    assert clean({"aiOff": "true", "people": [{"name": "A", "steps": [{"text": "t", "ai": True}]}]})["people"][0]["steps"][0]["ai"] is False


def test_caps_and_enums():
    p = clean(dict(GOOD, team="x" * 500, status="Partially", challenges=[dict(problem="p", state="DONE")] * 9))
    assert len(p["team"]) <= 40 and p["status"] == "partly" and len(p["challenges"]) == 4 and p["challenges"][0]["state"] == "solved"
    assert clean(dict(GOOD, link="javascript:alert(1)"))["link"] == ""


def test_slug_stable():
    assert slug("Team Nudge Cart") == slug("nudge cart") == "nudgecart"


def test_store_idempotent_and_versions():
    s = MemoryStore()
    p = clean(GOOD)
    a = s.save(p); b = s.save(p)
    assert a is b and a["version"] == 1
    c = s.save(clean(dict(GOOD, now="Changed")))
    assert c["version"] == 2 and c["first"] == a["first"] and len(s.all()) == 1


def test_store_concurrent_posts():
    s = MemoryStore()
    ts = [threading.Thread(target=s.save, args=(clean(dict(GOOD, teamNo=i, team=f"T{i}")),)) for i in range(1, 16)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(s.all()) == 15


def test_store_failed_write_is_kept_and_retried():
    class Flaky(MemoryStore):
        fail = True
        def _write(self, path, rec):
            if self.fail:
                raise OSError("down")
    s = Flaky(); s.save(clean(GOOD)); s.flush()
    assert len(s.all()) == 1 and len(s.pending) == 1
    s.fail = False
    assert s.flush() == 0


def test_synth_verify_drops_invented_quotes():
    a = clean(GOOD); b = clean(dict(GOOD, teamNo=3, team="Refund Desk", now="Moved the input box to the top"))
    raw = dict(threads=[dict(title="t", line="l", quotes=[dict(team="team02", text="Co-op shares only monthly totals"),
                                                        dict(team="team03", text="Moved the input box to the top")]),
                        dict(title="fake", line="l", quotes=[dict(team="team02", text="We invented this sentence here"),
                                                           dict(team="team03", text="Moved the input box to the top")])],
               pairs=[dict(a="team02", b="team03", why="w", qa="Co-op shares only monthly totals", qb="Moved the input box"),
                      dict(a="team02", b="team02", why="w", qa="Co-op shares only", qb="Co-op shares only")])
    v = SY.verify(raw, [a, b])
    assert [t["title"] for t in v["threads"]] == ["t"] and len(v["pairs"]) == 1


def test_synth_without_key_is_none():
    assert SY.synthesize([clean(GOOD), clean(dict(GOOD, teamNo=3))], "", "m") is None


def test_github_store_against_fake_api():
    from fake_github import Fake
    from board.store import GitHubStore
    F = Fake()
    s = GitHubStore("t", "o/r", "lab-board-data", api=F.url)
    assert "lab-board-data" in F.branches and not s.all()
    ts = [threading.Thread(target=s.save, args=(clean(dict(GOOD, teamNo=i, team=f"T{i}")),)) for i in range(1, 8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    s.flush()
    assert not s.pending and F.writes == 7
    F.fail_next = 2
    s.save(clean(dict(GOOD, teamNo=1, team="T1", now="changed"))); s.flush()
    assert not s.pending
    s.put_file("roster.json", {"teams": {"1": "T1"}})
    s2 = GitHubStore("t", "o/r", "lab-board-data", api=F.url)
    assert len(s2.all()) == 7 and s2.get_file("roster.json")["teams"]["1"] == "T1"
    assert max(r["version"] for r in s2.all().values()) == 2
    s2.save(clean(dict(GOOD, teamNo=2, team="T2", now="again"))); s2.flush()
    assert not s2.pending


def test_github_outage_at_start_keeps_posts_and_recovers():
    from fake_github import Fake
    from board.store import GitHubStore
    F = Fake()
    s0 = GitHubStore("t", "o/r", "lab-board-data", api=F.url)
    s0.save(clean(dict(GOOD, teamNo=9, team="Saved earlier"))); s0.flush()
    F.down = True
    s = GitHubStore("t", "o/r", "lab-board-data", api=F.url)  # starts during the outage, never raises
    assert not s.loaded and s.error
    s.save(clean(dict(GOOD, teamNo=1, team="During outage"))); s.flush()
    assert len(s.pending) == 1  # kept, not silently dropped
    F.down = False
    s.next_try = 0
    assert s.flush() == 0 and s.loaded and not s.error
    names = sorted(r["post"]["team"] for r in s.all().values())
    assert names == ["During outage", "Saved earlier"]
    s3 = GitHubStore("t", "o/r", "lab-board-data", api=F.url)
    assert len(s3.all()) == 2


def test_report_view_escapes_script_terminators():
    html = (Path(__file__).parent.parent / "board" / "board.html").read_text(encoding="utf-8")
    assert 'replace(/</g, "\\\\u003c")' in html and 'sandbox="allow-scripts' in html


def test_loop_events_cleaned():
    d = dict(GOOD, loop=[dict(t="15:47", who="Tom", what="plan", d="team"), dict(t="15:05", who="Wen", what="Review", d="BUILD"),
                         dict(t="1605", who="Priya", what="step"), dict(t="25:00", who="Tom", what="plan"), dict(t="15:50", who="", what="plan"),
                         dict(t="15:51", who="Tom", what="rm -rf"), "junk", dict(t="15:52", who="Tom", what="check", d="maybe")] + [dict(t="16:00", who="X", what="idea")] * 50)
    lp = clean(d)["loop"]
    assert lp[:3] == [dict(t="15:47", who="Tom", what="plan", d="team"), dict(t="15:05", who="Wen", what="review", d="build"), dict(t="16:05", who="Priya", what="step", d="")]
    assert lp[3] == dict(t="15:52", who="Tom", what="check", d="")
    assert len(lp) <= 40
    assert clean(decode(encode(d)))["loop"] == lp
    assert clean(dict(GOOD))["loop"] == []


def test_loop_times_outside_the_meeting_are_dropped_and_decisions_cleaned():
    d = dict(GOOD, loop=[dict(t="09:02", who="Tom", what="plan"), dict(t="15:50", who="Tom", what="decision")],
             decisions=[dict(who="Sara", text="Yes/no outcome", why="Rating measures intention"), dict(who="x", text=""), "junk"] + [dict(who="A", text="t")] * 9)
    c = clean(d)
    assert [e["t"] for e in c["loop"]] == ["15:50"] and c["loop"][0]["what"] == "decision"
    assert c["decisions"][0] == dict(who="Sara", text="Yes/no outcome", why="Rating measures intention") and len(c["decisions"]) <= 4
