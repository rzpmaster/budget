# GitHub delivery

The CI workflow runs for every pull request aimed at main. It installs the backend and frontend dependencies, runs the backend tests, frontend linting and type check, then builds the frontend.

After a pull request is merged, the push to main runs the same checks. If they pass, it publishes these images to GitHub Container Registry:

- ghcr.io/rzpmaster/budget-api:latest
- ghcr.io/rzpmaster/budget-web:latest
- the same two images tagged with the merge commit SHA

The image workflow gives the GitHub Actions token package-write permission. The repository package settings must allow the workflow to publish. For servers outside GitHub Actions, make the two packages public or log Docker in to ghcr.io with a token that has read:packages permission.

## Protect main

Configure this in the repository Settings, Rules, Rulesets:

1. Create a branch ruleset that targets the default branch, main.
2. Enable Require a pull request before merging and Require approvals. Set the required approval count that fits the team.
3. Enable Require status checks to pass and select the backend and frontend jobs from the CI and release images workflow.
4. Enable Block force pushes and Block deletions.
5. Do not add ordinary contributors to the bypass list.

With this rule, contributors cannot push directly to main. A pull request must pass CI before it can merge; the successful merge then produces the new images.

## Container update path

The image compose file contains an updater service using Watchtower's HTTP API mode. It has access to the Docker socket, but it exposes no host port. Only the API container can call it over the private Compose network, using a token from the environment file.

An organization administrator can select Check and update under Preferences in the web app. The browser calls the authenticated API endpoint, which records the action and asks the updater to pull the latest tagged images and recreate the labelled web and API containers. The running API is expected to restart during this operation. The page polls for a new frontend build for 40 seconds and reloads automatically when it appears.

Keep the updater token private. Anyone who can call this updater can cause labelled containers on the Docker host to be recreated.
