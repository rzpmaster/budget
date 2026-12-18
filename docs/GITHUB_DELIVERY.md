# GitHub delivery

The CI workflow runs for every pull request aimed at main. It installs the backend and frontend dependencies, runs the backend tests, frontend linting and type check, then builds the frontend.

After a pull request is merged, the push to main runs the same checks. If they pass, it publishes these images to GitHub Container Registry:

- ghcr.io/rzpmaster/budget-api:latest
- ghcr.io/rzpmaster/budget-web:latest
- the same two images tagged with the merge commit SHA

Both GHCR packages are public. CI writes the commit SHA to the OCI index annotation `org.opencontainers.image.revision` and embeds it in each running application. Only main publishes the latest tags.

## Protect main

Configure this in the repository Settings, Rules, Rulesets:

1. Create a branch ruleset that targets the default branch, main.
2. Enable Require a pull request before merging and Require approvals. Set the required approval count that fits the team.
3. Enable Require status checks to pass and select the backend and frontend jobs from the CI and release images workflow.
4. Enable Block force pushes and Block deletions.
5. Do not add ordinary contributors to the bypass list.

With this rule, contributors cannot push directly to main. A pull request must pass CI before it can merge; the successful merge then produces the new images.

## Container update path

The root image Compose file includes Watchtower in HTTP API mode. The edge template uses an optional [overlay](examples/budget/docker-compose.updates.yaml). The updater has Docker socket access, requires a token, publishes no port and selects only enabled containers in this Compose project’s scope.

Only IDs in `SUPER_ADMIN_IDS` can check and install releases, regardless of ledger role. With `IMAGE_TAG=latest`, the API checks both public GHCR indexes and rechecks the requested SHA before recording the request and triggering Watchtower. Watchtower follows the latest tags. The browser waits up to three minutes for both running builds to match the requested SHA before reloading. A timeout does not certify success. See [deployment instructions](DEPLOYMENT.md#self-update).

Keep the updater token private. Anyone who can call this updater can cause labelled containers on the Docker host to be recreated.
