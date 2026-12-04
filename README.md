# BDS 5880 Lab Board

Each team clicks **Post to the class board** under its Lab Report in Claude. The report's own script packs the report into the link, so nothing is typed or uploaded. The board shows every team live:

- **Wall** (W): one tile per team, landing as teams post, with a dot per team still missing.
- **Teams** (P): one team per screen, advancing every 30 seconds (Space pauses, arrows step).
- **How teams worked** (L): one band per team with a lane per person. Dots are teammates' notes, coloured by what the Builder did with them. Squares are build steps and rings are checks. It appears for reports that include the team's session file.
- **AI synthesis** (S): common threads across teams and teams that should talk, each quote checked word for word against the reports. Nothing appears when no quote survives the check.
- **Full report** (R): the Lab Report exactly as the team saw it.
- Admin (`&admin=1`): receipts CSV for grading, team list, hide a post.

Code: `streamlit_app.py` (routes), `board/codec.py` (decode and repair any post), `board/store.py` (GitHub data branch, retries, memory fallback), `board/synth.py` (grounded synthesis), `board/board.html` (the board), `template.html` (the Lab Report template, kept in step with 5880-678 `4 Sources/Lab Briefs/template.html`).

Tests: `python3 -m pytest -q tests` (codec fuzzing, store concurrency and GitHub conflicts against a fake API, synthesis quote check, app routes). Setup: DEPLOY.md.

## The review

The board opens on **Review**: one team per screen with its goal, was and now, one decision, the team's own question, and next steps. Arrow keys move and 1 to 9 jump to a team. Teams that have not posted show as a placeholder. `?all=1` adds the Wall, Teams, How teams worked, AI synthesis and Full report views.
