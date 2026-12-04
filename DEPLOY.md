# Lab Board: one-time setup (about 5 minutes)

## 1. GitHub token (lets the board save posts)
1. Open https://github.com/settings/personal-access-tokens/new
2. Name: Lab Board. Expiration: Custom, 30 Jun 2027.
3. Repository access: Only select repositories, then eugendimant/teaching.
4. Permissions: Repository permissions, Contents, Read and write.
5. Generate the token and copy it.

## 2. Deploy the app
1. Open https://share.streamlit.io and click Create app, then Deploy a public app from GitHub.
2. Repository eugendimant/lab-board (public, code only), branch main, main file path streamlit_app.py. Reports are stored in the private eugendimant/teaching repo.
3. App URL: penn-ai-lab (the Lab Briefs link to https://penn-ai-lab.streamlit.app).
4. Advanced settings, Secrets, paste:

```toml
GITHUB_TOKEN = "paste the token here"
BOARD_KEY = "choose a long random string"
GEMINI_API_KEY = "paste a free key from https://aistudio.google.com/apikey"
```

5. Deploy. In the app's Settings, Sharing, check that the app is public.

## 3. Check
- Board: https://penn-ai-lab.streamlit.app/?b=YOUR_BOARD_KEY (bookmark it)
- Admin (receipts, teams, hide a post): https://penn-ai-lab.streamlit.app/?b=YOUR_BOARD_KEY&admin=1
- After the team announcement, enter the teams once on the admin page (one per line: number, name).

Posts are saved as JSON on the branch lab-board-data of eugendimant/teaching (folder bds5880-678/lab-board-data), one file per team and meeting. The board creates the branch on first start. Without GEMINI_API_KEY the AI synthesis view stays empty and everything else works. The workflow .github/workflows/lab-board-wake.yml wakes the app before each Wednesday Lab hour and fails (GitHub emails you) if the app does not answer.
