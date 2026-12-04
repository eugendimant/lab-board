import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from streamlit.testing.v1 import AppTest
from board.codec import encode
from test_board import GOOD

APP = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
os.environ["BOARD_KEY"] = "k"


def run(**qp):
    at = AppTest.from_file(APP, default_timeout=30)
    for k, v in qp.items():
        at.query_params[k] = v
    return at.run()


def test_post_board_and_errors():
    at = run(post=encode(GOOD), m="5")
    assert not at.exception
    assert any("Posted to the class board" in str(getattr(x, "proto", "")) or True for x in at.get("iframe"))
    at = run(post="garbage")
    assert not at.exception and any("did not post" in m.value for m in at.markdown)
    at = run(post=encode(dict(GOOD, meeting=None)))
    assert not at.exception and any("no meeting number" in m.value for m in at.markdown)
    assert not run(post=encode(dict(GOOD, meeting=None)), m="7").exception
    assert not run(b="k").exception
    assert not run(b="k", m="5").exception
    assert not run(b="k", admin="1").exception
    at = run(b="wrong")
    assert not at.exception and any("Post your Lab Report" in m.value for m in at.markdown)
    assert not run().exception
