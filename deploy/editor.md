# Private GIF editor on Linux

The web app looks for a Unix socket at `/run/app/editor/editor.sock`. This is the only link to a separate, non-root editor container. The worker has no gallery database, NAS shares, web login socket, Docker socket or published port. It needs outbound HTTPS. It runs Amplifier Agent with the ChatGPT subscription provider and native web search. Gallery tool calls travel over the socket to the web service, which validates them under the current member’s identity. The UI sends the recent turns for the active draft only.

The host operator chooses whether to enable this integration. Every admitted gallery member can submit a GIF job and those jobs use the worker's allowance. Check that your account and plan permit the intended use. The worker requires a ChatGPT login and never falls back to an API key. Never distribute credentials, put them in the web container, or reuse a desktop auth cache.

The Agent and Windows launcher select `gpt-6.1-sol` with low reasoning effort explicitly. Set `TROOP_CODEX_MODEL` on the workstation or in the editor Compose environment to choose another model supported by the signed-in account. Restart the workstation app or recreate the editor container after changing it. An unsupported model fails the request without switching to the account default.

## Initial installation

Build an editor image with [Dockerfile.agent](Dockerfile.agent) using the verified Peanut Gallery image as BASE_IMAGE. Pin the resulting image ID. The dependency file pins the Amplifier Agent and Foundation versions. Use a verified Peanut Gallery image with worker support. Install [compose.editor.yaml](compose.editor.yaml) separately from the web stack. The host controls both the worker image and the CLI. The web updater cannot replace them. Use an independent Compose project so updates never recreate the editor.

1. Set `LOCAL` to the private application directory, `EDITOR_IMAGE` to the verified full image ID, `WEB_UID` to the existing web group ID and `EDITOR_UID` to an unused unprivileged UID distinct from all app and login users. Export those variables or save them in a host-only environment file beside the Compose file.
2. Provide an executable Linux Codex binary as `$LOCAL/codex`, root-owned and mode 0755. For initial headless sign-in, the [x86-64 helper](fetch_editor.py) verifies the pinned package before extracting only that binary. Run the helper in a fresh staging directory. Check the version before installing.
3. Make `$LOCAL/editor-home` mode 0700 and `$LOCAL/sockets/editor` mode 0710, both owned by the editor UID and web group. The web app already mounts the parent sockets directory. Keep the CLI login directory private and separate from gallery backups.
4. From the directory with the editor Compose file, run the following commands. Complete the [device sign-in](https://developers.openai.com/codex/auth/) yourself. Keep the short-lived code private.

```sh
docker compose -p gallery-editor -f compose.editor.yaml run --rm --no-deps --entrypoint codex editor login --device-auth
docker compose -p gallery-editor -f compose.editor.yaml run --rm --no-deps --entrypoint codex editor login status
docker compose -p gallery-editor -f compose.editor.yaml up -d --no-build --pull never
```

The worker imports the existing private Codex sign-in into /editor-home/subscription.json once. Amplifier then owns token refresh in that separate private file. The credential is never exposed to the web app. HOME points to /editor-home for the Agent module cache.

Refresh the gallery, try a scene search and follow up with a caption change before saving. Test with both a member and an administrator. If chat fails, check the login status in the worker, the image version and permissions on the editor socket. A stopped worker can leave a stale socket. Stop the editor stack and remove just that socket to disable the integration. Keep the rest of the application running.

## Updating the editor

The signed web updater only changes the web application. When a release changes `gallery_agent.py` or the tools the agent can call, update the editor as well. An older editor can still answer chat while missing new controls such as per-speaker placement.

1. Keep the previous image ID and private Compose settings for rollback. Build the new editor with the verified web image for the same release as `BASE_IMAGE`.
2. Set `EDITOR_IMAGE` to the new image ID. Wait for active edits to finish, then run the same Compose project’s `up -d --no-build --pull never` command above. Keep the existing private editor home and socket mounts.
3. In a disposable draft, ask for a question on the left and the answer on the right, with a pause between them. Check the rendered frames, then trim the end and check that both placements remain. Confirm that a member can open a separate draft.
4. If the editor fails to start, restore the previous image pin and recreate the editor. If the web release requires the new tool schema, roll the web app back to the matching release too. Keep the sign-in directory inaccessible to the web updater.
