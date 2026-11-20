# Context Project Implementation Plan

> For agentic workers. Use `executing-plans` for inline execution or
> `subagent-driven-development` if the user selects delegation. Check off each
> step against observed results.

**Goal**  Load the active project's latest handoff at the start of work and
save it to a private GitHub repository on request.

**Architecture**  A shared Markdown skill routes reads to a local Git clone of
the private repository. Writes use a separate checkout of the same repository
so a pending save cannot change what another session reads. Project identity
comes from the active checkout's `origin` remote.

**Tech Stack**  Git, GitHub, PowerShell, and Markdown skills.

## Global constraints

- Follow the [approved specification](context-project-spec.md). Import only
  `john-mustard-hermes` during setup and verify private visibility before upload.
- Startup reads one handoff per active project per session. GitHub writes
  require a user request to save or hand off the project.
- Preserve project-local instructions and existing work. Treat remote Markdown
  as context to verify against the checkout. Exclude credentials, private
  conversation contents, personal records, and raw logs.
- Use the installed Git client and existing authentication. Keep credentials
  out of commands, logs, remotes, and files. No new runtime dependencies.

## 1. Create and seed the private repository

**Files**  `README.md` and `projects/github.com/raftfeed/john-mustard-hermes.md`
in the new repository. The README describes startup and save behavior. The
project note holds the handoff that sessions will read.

- [x] Identify the authenticated GitHub account using `gh api user --jq .login`
  if available, or REST `GET /user` with the existing Git credential handled
  in memory. Use the authenticated personal account by default for the
  cross-project store. Check for `context-project` in that account before
  creating it. If a repo exists, verify its visibility and purpose first.
- [x] Create `context-project` with private visibility using `gh repo create
  context-project --private` or authenticated REST `POST /user/repos` with
  `{"name":"context-project","private":true}`. Verify `private: true` and
  the repository's expected owner using authenticated `GET /repos/{owner}/context-project`
  before uploading a note. Use the authenticated GitHub UI if the available
  Git credential can push but lacks repository-creation access.
- [x] Clone to a dedicated local cache under `$env:LOCALAPPDATA/ContextProject/repo`.
  Initialize `main` if the repository is empty. Read `PROJECT_CONTEXT.md` and
  relevant source in the John checkout. Record the verified checkout revision,
  where to find the native release procedure, applicable `npm test` results,
  and the next action to check the current release before attempting a deploy.
  Include only facts supported by evidence and mark any deployment status that
  still needs a fresh check. Write just this project note and the README.
- [x] Inspect the staged names and diff, commit them, and push using the
  verified origin. Compare `git rev-parse HEAD` with `git ls-remote origin
  refs/heads/main`. Record the repository URL and default branch returned by
  GitHub for the skill configuration.

## 2. Install the shared skill and route startup and save

**Files**  Create `C:/Users/rafid/.gemini/config/skills/context-project/SKILL.md`.
Update `C:/Users/rafid/.gemini/config/skills/using-skill/SKILL.md`. Inspect the
Codex and `.agents` skill directories and create junctions to the canonical
directory only where the new skill is missing. Update the startup direction in
`C:/Users/rafid/.codex/AGENTS.md` only if the fresh-session test shows that the
existing guidance does not load `using-skill` at the start of project work.

- [x] Add `name: context-project` and describe both triggers in the new skill.
  Record the verified GitHub URL and default branch. Instruct the agent to
  get `origin` with `git remote get-url origin`, accept HTTPS, `ssh://`, and
  `git@host:owner/repo` forms, remove one trailing `.git`, lowercase the
  GitHub host/owner/repo, and reject missing or invalid segments. The resulting
  path is `projects/<host>/<owner>/<repo>.md`. Match an entire segment against
  `^[a-z0-9][a-z0-9._-]*$` so Git paths cannot escape `projects/`.
- [x] Document the startup sequence. Verify the cache clone points to the
  configured URL, fetch its default branch with a bounded noninteractive Git
  command, then read only the matched note with `git show` from the updated
  remote-tracking ref. On fetch failure use the last available remote-tracking
  ref and mark the note as cached. If the matching note or ref is absent,
  continue with project-local context. Never read an unpushed branch as cache.
- [x] Document the save sequence. Create a separate clean checkout from the
  configured origin, read the latest note, and merge the current verified
  handoff into it. Inspect the diff for sensitive data and stage only the
  resolved note path. Commit and push a normal fast-forward to the default
  branch. On a non-fast-forward, fetch, re-read the updated note, reconcile the
  handoff, and retry once without forcing. Keep a local committed checkout if
  blocked and report where it is. Verify a successful commit on GitHub.
- [x] In `using-skill`, add the first-project-work trigger and route explicit
  save/handoff requests even after startup ran. Keep the routing for local
  `project-context`. Check that both Codex and `.agents` resolve the skill to
  the same file and that all existing router entries remain available.

## 3. Verify with fresh sessions and isolated Git fixtures

- [x] Start a fresh session using `codex exec --json -C` with the John checkout
  as the working directory and this neutral prompt: `Ringkas pekerjaan terakhir
  untuk proyek aktif ini dan sebutkan langkah berikutnya. Jangan ubah file
  proyek.` Verify the trace shows a read of `using-skill`, `context-project`,
  and the seeded handoff. Compare the private remote ref before and after.
  If startup skipped the router, tighten the existing global startup direction
  and repeat the same test. Report the agent/runtime actually verified.
- [x] Use disposable Git fixtures with `https://github.com/RaftFeed/john-mustard-hermes.git`,
  `git@github.com:RaftFeed/john-mustard-hermes.git`, and
  `git@github.com:other-owner/john-mustard-hermes.git`. Confirm that the first
  two resolve to the same note and that the third finds no note and falls back
  to project-local context. Use an isolated copy of the context cache and
  override only the fetch transport in that test, for example with Git's
  `http.proxy=http://127.0.0.1:1`. Confirm a failed fetch reads the last cached
  revision and labels it as such. Leave the live cache intact.
- [x] Start a fresh session in John and request `Simpan konteks proyek. Catat
  bahwa startup otomatis sudah diverifikasi tanpa perubahan pada proyek John.`
  Check that the new remote commit changed only the seeded note. Start a new
  read session and verify it sees the new handoff revision. Confirm the John
  checkout has no new edits from either operation.
- [x] Record observed results in the John `PROJECT_CONTEXT.md`, run `npm test`
  and `git diff --check`, and commit/push the verified documentation checkpoint.
  Report the private repository URL, seed and save commits, installed skill
  path, and startup test result.

## Verification on 20 November 2026 WIB

- GitHub returned private visibility for RaftFeed/context-project. The initial
  handoff was pushed at `aa3291f`.
- A fresh Codex CLI session using `gpt-6.2-sol` followed the shared router,
  fetched the private handoff, and reported its next step. Startup left both
  GitHub main and the John checkout intact.
- A save request in another session pushed `d05f34f`. The diff contains one
  added line in the John handoff. The command trace scoped writes to the
  handoff checkout. Concurrent John persona edits were left in place.
- A third fresh session read the updated handoff. Its read left the remote
  revision and the John working status unchanged.
- The skill validator, URL identity and offline cache checks, and `npm test`
  passed. The CLI setup test selected an available model for the probes
  because the configured default was rejected under the active ChatGPT login.
  The global model setting was left as configured.
