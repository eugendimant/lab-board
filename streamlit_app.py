"""BDS 5880 Lab Board. Teams post their Lab Report from Claude with one click; the board shows every team live.

Secrets (Streamlit app settings): GITHUB_TOKEN (contents read/write on eugendimant/teaching), BOARD_KEY (the board
opens only with ?b=BOARD_KEY), GEMINI_API_KEY and LAB_MODEL (optional, for the AI synthesis). See DEPLOY.md."""
from __future__ import annotations
import csv, io, json, os, threading, time
from pathlib import Path
import streamlit as st
import streamlit.components.v1 as components
from board.codec import decode, clean, PostError, MEETINGS
from board.store import GitHubStore, MemoryStore, ROOT
from board import synth as SY

HERE = Path(__file__).parent
st.set_page_config(page_title="BDS 5880 Lab Board", page_icon=None, layout="wide", initial_sidebar_state="collapsed")


def secret(name: str, default: str = "") -> str:
    try:
        return str(st.secrets.get(name, os.environ.get(name, default)))
    except Exception:
        return os.environ.get(name, default)


@st.cache_resource
def get_store():
    tok = secret("GITHUB_TOKEN")
    if tok:  # never raises: a failed first load is retried on later flushes, with posts kept pending meanwhile
        return GitHubStore(tok, secret("LAB_REPO", "eugendimant/teaching"), secret("LAB_BRANCH", "lab-board-data"))
    s = MemoryStore(); s.error = "No GITHUB_TOKEN is set. Posts are kept in memory only."
    return s


@st.cache_resource
def synth_state():
    S = dict(lock=threading.Lock(), res={}, running=set())
    demo = os.environ.get("LAB_SYNTH_DEMO")  # testing only: a saved synthesis for one meeting, "5:/path.json"
    if demo and ":" in demo:
        m, path = demo.split(":", 1)
        try:
            S["res"][int(m)] = json.loads(Path(path).read_text())
        except Exception:
            pass
    return S


def kick_synth(meeting: int, posts: list[dict]) -> None:
    S, key = synth_state(), secret("GEMINI_API_KEY")
    if not key or len(posts) < 2:
        return
    fp = SY.fingerprint(posts)
    with S["lock"]:
        cur = S["res"].get(meeting)
        if (cur and cur.get("fp") == fp) or (meeting, fp) in S["running"]:
            return
        S["running"].add((meeting, fp))

    def run():
        try:
            r = SY.synthesize(posts, key, secret("LAB_MODEL", "gemini-flash-latest"))
            with S["lock"]:
                if r:
                    S["res"][meeting] = r
                elif meeting in S["res"] and S["res"][meeting].get("fp") != fp:
                    pass  # keep the last good synthesis rather than show nothing
        finally:
            with S["lock"]:
                S["running"].discard((meeting, fp))
    threading.Thread(target=run, daemon=True).start()


TEMPLATE = (HERE / "template.html").read_text(encoding="utf-8") if (HERE / "template.html").exists() else ""
BOARD_HTML = (HERE / "board" / "board.html").read_text(encoding="utf-8")

st.markdown("""<style>
#MainMenu,header,footer,[data-testid="stToolbar"],[data-testid="stDecoration"],[data-testid="stStatusWidget"]{display:none!important}
.stApp{background:#0E1217}
.block-container{padding:0!important;max-width:100%!important}
[data-testid="stVerticalBlock"]{gap:0}
iframe{display:block}
.lb-form{max-width:760px;margin:9vh auto 0;padding:0 24px;color:#E9EDF2;font-family:"Segoe UI","Helvetica Neue",Arial,sans-serif}
.lb-form h1{font:400 40px/1.1 Georgia,serif;margin:0 0 12px}
.lb-form p{color:#8C97A6;font-size:17px;line-height:1.45}
.stTextArea textarea{background:#151B22!important;color:#E9EDF2!important;border:1px solid #26303B!important;font-family:ui-monospace,Consolas,monospace!important}
.stButton button{background:#D9A441!important;color:#0E1217!important;border:0!important;font-weight:700!important}
</style>""", unsafe_allow_html=True)


def board_json(meeting: int, recs: list[dict], **kw) -> str:
    roster = get_store().get_file("roster.json", {}) or {}
    S = synth_state()
    B = dict(meeting=meeting, posts=recs, roster=roster.get("teams", {}) if meeting != 1 else {},
             template=TEMPLATE, date=roster.get("dates", {}).get(str(meeting), ""))
    B.update(kw)
    res = S["res"].get(meeting)
    B["synth"] = res
    B["synthState"] = "off" if not secret("GEMINI_API_KEY") else ("running" if any(m == meeting for m, _ in S["running"]) else "idle")
    return json.dumps(B, ensure_ascii=False).replace("</", "<\\/")


def render(B: str, key: str) -> None:
    st.markdown("<style>[data-testid=\"stMain\"],section.stMain,section.main,[data-testid=\"stAppViewContainer\"]{overflow:hidden!important}</style>", unsafe_allow_html=True)
    components.html(BOARD_HTML.replace("/*BOARD*/{}/*END*/", B), height=860, scrolling=False)


def by_meeting(recs: dict) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for r in recs.values():
        m = r.get("post", {}).get("meeting", 0)
        out.setdefault(m, []).append(r)
    return out


qp = st.query_params
store = get_store()

# ---------- a team posts ----------
payload = qp.get("post")
if payload:
    try:
        post = clean(decode(payload))
        if not post["meeting"]:
            try:
                m = int(qp.get("m", "0"))
                post["meeting"] = m if m in MEETINGS else 0
            except ValueError:
                pass
        if not post["meeting"]:
            raise PostError("This report has no meeting number. Ask Claude to fix the meeting in the report and post again.")
        rec = store.save(post, source="link")
        recs = by_meeting(store.all()).get(post["meeting"], [])
        kick_synth(post["meeting"], [r["post"] for r in recs])
        render(board_json(post["meeting"], [rec], single=True, count=len(recs)), "post")
    except PostError as e:
        st.markdown(f'<div class="lb-form"><h1>That did not post</h1><p>{e}</p></div>', unsafe_allow_html=True)
    st.stop()

# ---------- the board ----------
bk = secret("BOARD_KEY")
if qp.get("b") is not None and (not bk or qp.get("b") == bk):
    if qp.get("admin"):
        st.markdown('<div class="lb-form"><h1>Lab Board admin</h1></div>', unsafe_allow_html=True)
        with st.container():
            _, mid, _ = st.columns([1, 3, 1])
            with mid:
                if getattr(store, "error", ""):
                    st.warning(store.error)
                if store.pending:
                    st.info(f"{len(store.pending)} post(s) waiting to be saved to GitHub.")
                allr = store.everything()
                st.subheader("Receipts")
                rows = [dict(meeting=r["post"]["meeting"], team_no=r["post"].get("teamNo") or "", team=r["post"]["team"],
                             members=r["post"]["members"], first_posted_utc=r.get("first", ""), last_posted_utc=r.get("posted", ""),
                             versions=r.get("version", 1), status=r["post"]["status"], hidden=bool(r.get("hidden")), path=p)
                        for p, r in sorted(allr.items(), key=lambda x: (x[1]["post"]["meeting"], x[1].get("first", "")))]
                buf = io.StringIO(); w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["meeting"]); w.writeheader(); w.writerows(rows)
                st.download_button("Download receipts (CSV)", buf.getvalue(), "lab_receipts.csv", "text/csv")
                st.dataframe([{k: v for k, v in r.items() if k != "path"} for r in rows], use_container_width=True, hide_index=True)
                st.subheader("Hide or restore a post")
                if rows:
                    pick = st.selectbox("Post", [r["path"] for r in rows], format_func=lambda p: f"M{allr[p]['post']['meeting']} {allr[p]['post']['team']}")
                    if st.button("Hide" if not allr[pick].get("hidden") else "Restore"):
                        store.set_hidden(pick, not allr[pick].get("hidden")); st.rerun()
                st.subheader("Teams")
                ros = store.get_file("roster.json", {}) or {}
                txt = st.text_area("One team per line: number, name", "\n".join(f"{k}, {v}" for k, v in sorted((ros.get("teams") or {}).items(), key=lambda x: int(x[0]))), height=160)
                if st.button("Save teams"):
                    teams = {}
                    for line in txt.splitlines():
                        if "," in line:
                            n, nm = line.split(",", 1)
                            if n.strip().isdigit() and nm.strip():
                                teams[str(int(n))] = nm.strip()
                    store.put_file("roster.json", dict(ros, teams=teams)); st.success(f"Saved {len(teams)} teams.")
        st.stop()

    @st.fragment(run_every=8)
    def live():
        store.flush_soon()
        bm = by_meeting(store.all())
        ms = sorted(m for m in bm if m in MEETINGS)
        try:
            m = int(qp.get("m", "0"))
        except ValueError:
            m = 0
        if m not in MEETINGS:
            latest = max(((max(r.get("first", "") for r in v), k) for k, v in bm.items() if k in MEETINGS), default=("", 0))
            m = latest[1] or 1
        recs = bm.get(m, [])
        kick_synth(m, [r["post"] for r in recs])
        prevs = [x for x in MEETINGS if x < m and x in bm]
        prev = {}
        for r in (bm.get(max(prevs), []) if prevs else []):
            ps = r["post"]
            if ps.get("teamNo") and ps.get("next"):
                prev[str(ps["teamNo"])] = "; ".join(n["task"] for n in ps["next"][:2])
        render(board_json(m, recs, meetings=sorted(set(ms) | {m}), view=qp.get("view"), all=bool(qp.get("all")), prev=prev), "board")
    live()
    st.stop()

# ---------- fallback: paste a board code ----------
st.markdown("""<div class="lb-form"><h1>Post your Lab Report</h1>
<p>Normally the <b>Post to the class board</b> button in your report does this. If you landed here instead, click that button again. If it still does not open, copy the board code under the button, paste it below and click Post.</p></div>""", unsafe_allow_html=True)
_, mid, _ = st.columns([1, 2, 1])
with mid:
    code = st.text_area("Board code", height=140, label_visibility="collapsed", placeholder="Paste the board code here")
    if st.button("Post", use_container_width=True) and code.strip():
        st.query_params["post"] = code.strip().replace("\n", "")
        st.rerun()
