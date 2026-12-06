// External clock for the crypto paper bot.
//
// GitHub's own `schedule` timer never fired for this repo, so this Worker asks
// GitHub to run the bot by hand (workflow_dispatch) every 10 minutes. It calls
// exactly one GitHub endpoint and holds exactly one secret (GITHUB_TOKEN).
//
// It never touches the Alpaca keys: those stay GitHub Actions secrets and the
// bot reads them inside Actions, as before. This Worker has no knowledge of
// them, no copy of them, and no way to reach them.
//
// Reads nothing from the repo, writes nothing to the repo. It presses the same
// "Run workflow" button a human would press.

const API_ROOT = "https://api.github.com";

// Defaults mirror wrangler.toml so the same code also works when pasted into
// the Cloudflare dashboard, where there is no wrangler.toml. A Worker
// environment variable of the same name overrides these.
const DEFAULT_OWNER = "reinekejason01-lang";
const DEFAULT_REPO = "crypto-paper-bot";
const DEFAULT_WORKFLOW = "bot.yml";
const DEFAULT_REF = "main";

/**
 * Read and sanity-check the non-secret target configuration.
 * Plain config only: owner, repo, workflow file, branch. No secrets here.
 */
export function resolveConfig(env = {}) {
  const config = {
    owner: env.GITHUB_OWNER || DEFAULT_OWNER,
    repo: env.GITHUB_REPO || DEFAULT_REPO,
    workflow: env.WORKFLOW_FILE || DEFAULT_WORKFLOW,
    ref: env.GIT_REF || DEFAULT_REF,
  };
  for (const [name, value] of Object.entries(config)) {
    if (typeof value !== "string" || value.length === 0) {
      throw new Error(`config ${name} is empty`);
    }
    if (!/^[A-Za-z0-9._/-]+$/.test(value)) {
      throw new Error(`config ${name} has characters GitHub will not accept: ${JSON.stringify(value)}`);
    }
  }
  return config;
}

/**
 * Build the one request this Worker ever makes.
 *
 * Matches POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches
 * with body {"ref": "<branch>"}. `ref` is the only required field; the bot's
 * workflow_dispatch takes no inputs, so nothing else belongs in the body.
 *
 * The token travels in the Authorization header only: never in the URL, never
 * in a query string, never in the body, never in a log line.
 */
export function buildDispatchRequest(env = {}) {
  const { owner, repo, workflow, ref } = resolveConfig(env);
  const token = env.GITHUB_TOKEN;
  if (typeof token !== "string" || token.length === 0) {
    throw new Error(
      "GITHUB_TOKEN is not set: run `npx wrangler secret put GITHUB_TOKEN` " +
        "(or add it in the Cloudflare dashboard under Settings > Variables and Secrets)",
    );
  }

  const url =
    `${API_ROOT}/repos/${owner}/${repo}/actions/workflows/` +
    `${encodeURIComponent(workflow)}/dispatches`;

  return {
    url,
    target: { owner, repo, workflow, ref },
    init: {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${token}`,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "crypto-bot-cron-trigger (Cloudflare Worker)",
      },
      body: JSON.stringify({ ref }),
    },
  };
}

function redact(text, env) {
  let out = String(text == null ? "" : text);
  const token = env && env.GITHUB_TOKEN;
  if (typeof token === "string" && token.length > 0) {
    out = out.split(token).join("***");
  }
  return out.replace(/\s+/g, " ").trim().slice(0, 300);
}

function hintFor(status) {
  if (status === 401 || status === 403) {
    return (
      "GitHub rejected the token. Re-create the fine-grained PAT with " +
      "Repository access = crypto-paper-bot and Actions = Read and write, then " +
      "run `npx wrangler secret put GITHUB_TOKEN` again (PATs expire - check the expiry date)."
    );
  }
  if (status === 404) {
    return (
      "Owner, repo, workflow file or branch not found. Check GITHUB_OWNER, " +
      "GITHUB_REPO, WORKFLOW_FILE and GIT_REF, and that bot.yml on main still " +
      "has `workflow_dispatch:`."
    );
  }
  if (status === 422) {
    return "GitHub rejected the payload - almost always a ref that does not exist. Check GIT_REF.";
  }
  if (status === 429) {
    return "Rate limited by GitHub. The next 10-minute tick will retry automatically.";
  }
  return "Unexpected answer from GitHub. Check the Actions tab and githubstatus.com.";
}

/**
 * Press "Run workflow" once. Logs one unmistakable line either way.
 * Throws on any non-2xx so Cloudflare records the invocation as an error.
 */
export async function dispatchWorkflow(env = {}, log = console.log, fetchImpl = fetch) {
  const { url, init, target } = buildDispatchRequest(env);
  const where = `${target.owner}/${target.repo} ${target.workflow} ref=${target.ref}`;
  const started = Date.now();

  let response;
  try {
    response = await fetchImpl(url, init);
  } catch (err) {
    const reason = err && err.message ? err.message : String(err);
    const message =
      `CRON-DISPATCH FAIL network error: ${reason} | target=${where} | ` +
      "check Cloudflare Worker logs and githubstatus.com; the next tick retries";
    log(message);
    throw new Error(message);
  }

  let body = "";
  try {
    body = await response.text();
  } catch {
    body = "";
  }

  if (!response.ok) {
    const message =
      `CRON-DISPATCH FAIL HTTP ${response.status} | target=${where} | ` +
      `body=${redact(body, env) || "(empty)"} | ${hintFor(response.status)}`;
    log(message);
    throw new Error(message);
  }

  // 204 no content (older API versions) or 200 with the new run's URLs.
  let runUrl = "";
  if (body) {
    try {
      const parsed = JSON.parse(body);
      runUrl = parsed.html_url || parsed.run_url || (parsed.workflow_run_id ? String(parsed.workflow_run_id) : "");
    } catch {
      runUrl = "";
    }
  }

  const message =
    `CRON-DISPATCH ok HTTP ${response.status} | target=${where} | ` +
    `ms=${Date.now() - started}${runUrl ? ` | run=${runUrl}` : ""}`;
  log(message);
  return { status: response.status, runUrl, message };
}

export default {
  // Called by the Cloudflare Cron Trigger(s) in wrangler.toml.
  async scheduled(controller, env, ctx) {
    const cron = (controller && controller.cron) || "(unknown)";
    console.log(`CRON-TICK firing for cron "${cron}" at ${new Date().toISOString()}`);
    ctx.waitUntil(dispatchWorkflow(env, (line) => console.log(line)));
  },

  // Read-only health page so this can be checked from a phone browser.
  // It deliberately never dispatches: it must not be possible to burn Actions
  // minutes by loading a URL.
  async fetch(request, env) {
    let config;
    try {
      config = resolveConfig(env);
    } catch (err) {
      return json({ ok: false, error: err.message }, 500);
    }
    const target = `${config.owner}/${config.repo}/actions/workflows/${config.workflow}`;
    return json({
      ok: Boolean(env && env.GITHUB_TOKEN),
      service: "crypto-bot-cron-trigger",
      dispatches: `${config.owner}/${config.repo} ${config.workflow} ref=${config.ref}`,
      token_configured: Boolean(env && env.GITHUB_TOKEN),
      schedule: "every 10 min (:02 :12 :22 :32 :42 :52 UTC, from wrangler.toml)",
      read_only: "this page never triggers a run - the cron trigger does",
      where_to_look: `https://github.com/${config.owner}/${config.repo}/actions/workflows/${config.workflow}`,
      actions_api: `https://api.github.com/repos/${target}/dispatches`,
    });
  },
};

function json(value, status = 200) {
  return new Response(JSON.stringify(value, null, 2) + "\n", {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}
