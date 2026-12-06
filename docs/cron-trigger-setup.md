# Make the bot run every 10 minutes, from your phone

GitHub's own timer has never fired for this repo, so a small free Cloudflare
Worker now presses "Run workflow" every 10 minutes instead. Everything below can
be done on a phone in a browser. Nothing costs money and no card is asked for.

Two accounts are involved. GitHub you already have. Cloudflare is new, free.

Do Part A, then Part B. Part B has two routes: **B1 is the phone route** (all
clicks, no terminal) and **B2 is the terminal route** if you ever have a
computer. Use B1 on a phone.

---

## Part A — create the GitHub token (5 minutes)

The token is the key that lets Cloudflare press "Run workflow". Give it the
narrowest possible power: this one repository, Actions only.

1. On your phone, open **github.com** and sign in.
2. Tap your avatar (top right) → **Settings**.
3. Scroll to the bottom → **Developer settings**.
4. Tap **Personal access tokens** → **Fine-grained tokens**.
5. Tap **Generate new token**.
6. **Token name:** type `cloudflare-cron-trigger`.
7. **Expiration:** pick **1 year** (you must replace it after that).
8. **Repository access:** choose **Only select repositories**.
9. In the dropdown, tick **crypto-paper-bot** only.
10. Scroll to **Permissions** → **Repository permissions**.
11. Find **Actions** → set it to **Read and write**. Change nothing else.
12. Scroll down → tap **Generate token**.
13. Tap the copy icon next to the token. It starts with `github_pat_`.
14. Paste it somewhere private and temporary — a notes app you will delete from, not email, not a chat.

That token can only start workflows in this one repo. It cannot read your code,
cannot touch your Alpaca keys (it never sees them), and cannot push.

---

## Part B1 — set up the Worker with no terminal (10 minutes)

1. On your phone, open **dash.cloudflare.com** and tap **Sign up**.
2. Enter an email, choose a password, tap **Create Account**. No card is requested.
3. Open the email Cloudflare sends and tap the **verify** link.
4. In the dashboard, tap **Workers & Pages** in the left menu.
5. Tap **Create** → **Workers** → **Start with Hello World!**.
6. Name it `crypto-bot-cron-trigger` → tap **Deploy**.
7. Tap **Edit code**.
8. Select everything in the editor and delete it.
9. Open **github.com/reinekejason01-lang/crypto-paper-bot/blob/main/workers/cron-trigger/src/index.js** in another tab, tap **Raw**, select all, copy.
10. Paste it into the Cloudflare editor, replacing what you deleted.
11. Tap **Deploy** (top right). Wait for "Deployed".
12. Go back to the Worker page → **Settings** → **Variables and Secrets**.
13. Tap **Add** → type of variable: **Secret**.
14. **Name:** type `GITHUB_TOKEN`.
15. **Value:** paste the `github_pat_...` token from Part A.
16. Tap **Save** / **Deploy**. Now delete the token from your notes app.
17. Still in **Settings**, open **Triggers** → **Cron Triggers** → **Add**.
18. Type this exactly: `2,12,22,32,42,52 * * * *`
19. Tap **Add** / **Save**.
20. Wait 15 minutes. Cloudflare can take that long to start a new timer.

The owner, repo, workflow file and branch are already written into the code as
defaults, so there is nothing else to fill in.

---

## Part B2 — set up the Worker with a terminal (if you have a computer)

1. Install Node.js from **nodejs.org** if it is not already there.
2. Open a terminal.
3. Paste: `cd path/to/crypto-paper-bot/workers/cron-trigger`
4. Paste: `npx wrangler login` — a browser opens, tap **Allow**.
5. Paste: `npx wrangler secret put GITHUB_TOKEN` — it asks for a value; paste the `github_pat_...` token and press Enter.
6. Paste: `npx wrangler deploy`
7. Wait 15 minutes for the cron trigger to start.

---

## Check that it fired

1. Open **github.com/reinekejason01-lang/crypto-paper-bot/actions/workflows/bot.yml**.
2. Within a minute of a `:02`, `:12`, `:22`, `:32`, `:42` or `:52`, a new run appears.
3. Tap the run. It says **workflow_dispatch** and takes about 25 seconds.
4. Tap the latest **state:** commit and read `paper/summary.txt`. It should show today's date.

If no run appears, open **dash.cloudflare.com** → **Workers & Pages** →
`crypto-bot-cron-trigger` → **Logs** and read the last line:

- `CRON-DISPATCH ok` — GitHub accepted it; look at the Actions tab again.
- `CRON-DISPATCH FAIL HTTP 401` — the token expired or was mistyped. Redo steps 11–16 of Part B1 with a new token.
- `CRON-DISPATCH FAIL HTTP 404` — the workflow file or branch name changed. Nothing to redo unless you renamed `bot.yml`.
- `CRON-TICK` but nothing after it — Cloudflare cannot reach GitHub; try again in ten minutes.

---

## Turn it off

1. Open **dash.cloudflare.com** → **Workers & Pages**.
2. Tap `crypto-bot-cron-trigger`.
3. Tap **Settings** → **Triggers** → the cron trigger → **Delete**.
4. The Worker now does nothing. To remove it fully, go back and tap **Delete** on the Worker.

Only do this once you have seen a real `event=schedule` run in the Actions tab —
that is GitHub's own timer working again. Otherwise the bot simply stops.

---

## What this does not change

- Your Alpaca key and secret stay exactly where they are, as GitHub Actions
  secrets. Nothing is copied anywhere.
- The bot's code, strategy, config and `state/` are untouched.
- The existing `cron:` line in `bot.yml` is untouched, so GitHub's own timer can
  still heal.
- The workflow's `concurrency: crypto-bot` block is untouched, so two triggers
  queue instead of colliding.
