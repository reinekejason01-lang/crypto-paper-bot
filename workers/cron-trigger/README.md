# cron-trigger — a free external clock for the bot

GitHub's own `schedule` timer has never fired for this repository: every run so
far is `event=workflow_dispatch`. This Worker is the belt to that suspenders. It
sits on Cloudflare's free plan and, every 10 minutes, presses the same "Run
workflow" button a human would press.

What it does, in full:

```
POST https://api.github.com/repos/reinekejason01-lang/crypto-paper-bot/actions/workflows/bot.yml/dispatches
Authorization: Bearer <GITHUB_TOKEN>      (encrypted Cloudflare secret)
Accept: application/vnd.github+json
Content-Type: application/json

{"ref": "main"}
```

That is the whole Worker. It reads nothing from the repo, writes nothing to the
repo, and never touches the Alpaca keys — those stay GitHub Actions secrets and
are read inside Actions exactly as before. No copy of them exists here, and this
Worker has no way to reach them.

## Files

| Path | What it is |
| --- | --- |
| `src/index.js` | The Worker: `scheduled()` dispatches, `fetch()` is a read-only health page |
| `wrangler.toml` | Cron expression and plain config (owner, repo, workflow file, branch). No secrets. |
| `../../docs/cron-trigger-setup.md` | Phone-friendly, click-by-click setup |

## Cost

Workers Free plan: 100,000 requests/day, five Cron Triggers per account, no
credit card. Six dispatches per hour is 144 a day, well inside the free tier.
The repository is public, so the Actions minutes this spends are free too.

## Deploy, from a terminal

```bash
cd workers/cron-trigger
npx wrangler login                                    # browser sign-in, free account
npx wrangler secret put GITHUB_TOKEN                  # paste the fine-grained PAT, press Enter
npx wrangler deploy
```

`wrangler deploy` prints the Worker's URL and its cron trigger. Cloudflare takes
up to 15 minutes to start honouring a new cron expression, so do not expect a
run in the first minute.

No computer to hand? Use the dashboard instead — every step is in
[`docs/cron-trigger-setup.md`](../../docs/cron-trigger-setup.md). The same
defaults are baked into `src/index.js`, so a pasted Worker needs only the
`GITHUB_TOKEN` secret and the cron expression.

## Verify that a dispatch fired

1. Worker logs: Cloudflare dashboard → Workers & Pages → `crypto-bot-cron-trigger`
   → Logs. Each tick writes one line:

   ```
   CRON-TICK firing for cron "2,12,22,32,42,52 * * * *" at 2026-12-06T14:22:03.114Z
   CRON-DISPATCH ok HTTP 204 | target=reinekejason01-lang/crypto-paper-bot bot.yml ref=main | ms=210
   ```

2. GitHub: <https://github.com/reinekejason01-lang/crypto-paper-bot/actions/workflows/bot.yml>
   — a new run with `event=workflow_dispatch` appears within about a minute, and
   `paper/summary.txt` is refreshed when it commits.

3. Health page: open the Worker's URL in a browser. It reports
   `token_configured: true` and the target it dispatches. It is read-only on
   purpose and never triggers a run.

## When it fails

The Worker never fails silently. Any non-2xx logs and throws a line starting
`CRON-DISPATCH FAIL`, with the HTTP status and the GitHub response body:

| Status | What it means and what to do |
| --- | --- |
| `401` / `403` | The PAT expired, was revoked, or lacks `Actions: Read and write` on this repo. Make a new PAT, then `npx wrangler secret put GITHUB_TOKEN`. |
| `404` | Owner, repo, workflow file or branch is wrong, or `bot.yml` on `main` lost its `workflow_dispatch:`. |
| `422` | `GIT_REF` names a branch that does not exist. |
| network error | Cloudflare could not reach `api.github.com`. Check githubstatus.com; the next tick retries. |

**PAT expiry is the one thing that will break this later.** Fine-grained tokens
expire (one year at most). Note the date and replace it before then; the Worker
will say `HTTP 401` if you forget.

## Overlap is already handled — do not change it

`.github/workflows/bot.yml` keeps:

```yaml
concurrency:
  group: crypto-bot
  cancel-in-progress: false
```

so a Worker dispatch that lands while a GitHub-cron run is in progress queues
instead of colliding. Two clocks therefore cost an extra queued run, never a
double order. Leave that block alone, and leave the existing `cron:` line alone
so the schedule can heal by itself if GitHub's timer starts working.

## Turning it off

Any one of these stops the dispatches immediately:

```bash
# Best when GitHub's own schedule starts working again: keep the Worker but
# remove its clock. An empty crons list deletes every trigger.
cd workers/cron-trigger
# set: crons = []      in wrangler.toml
npx wrangler deploy

# Or delete the Worker and its trigger entirely (free plan slot released):
npx wrangler delete
```

On a phone: Cloudflare dashboard → Workers & Pages → `crypto-bot-cron-trigger`
→ either **Settings → Triggers → delete the cron trigger** (quietest), or
**Delete** the Worker.

If you disable the Worker before GitHub's timer heals, the bot stops running.
Check the Actions tab for a real `event=schedule` run for a day or two before
you switch this off.

## Not proven from here

This Worker has been syntax-checked, type-linted by hand and exercised against a
fake `fetch` that asserts the URL, method, headers and body byte for byte. It has
**not** been deployed and it has **not** dispatched a real run, because that
needs the Cloudflare account and the PAT. Proof that it works is a
`CRON-DISPATCH ok` line in the logs and a new `workflow_dispatch` run in the
Actions tab.
