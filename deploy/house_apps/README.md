# House Apps

Reusable LAN authentication and signed deployment for a Linux Docker app. Adapted from [Shadow Cauldron](https://github.com/robotdad/shadow-cauldron) under the MIT license. Each installation owns its account allowlist, session cookies, credentials, service users, sockets, version history and signing key. This is shared code with separate sign-ins per application.

## Application contract

Keep this directory under deploy/ in a repository. Provide a reviewed deploy/Dockerfile, deploy/Dockerfile.dockerignore with one explicit !filename per UTF-8 app source and a deploy/compose.yaml with a single app service. Use an immutable APP_IMAGE, a non-root user, read-only source mounts, private writable data and an isolated socket directory. Never run the application with access to Docker. The proxy is the only HTTP ingress. Its authenticated subrequest overwrites X-House-User with the stable member identifier and removes cookies. Never expose the app on a second listener. Validate the origin and membership again in the app. Do not use preview accounts as hosted identities.

Serve HTTP over sockets/app.sock with mode 0660 and the proxy group. Read app.json for the origin and member mapping. Implement GET /_house/health on the private socket with JSON booleans ready and active. Include active renders, writes and long-running jobs. Put account management at /login?manage=1, update administration at /admin/updates and sign out through POST /auth/logout with the X-House header set to 1, JSON body {} and the configured Origin. The broker independently enforces update access.

## First installation

For a private LAN with UGOS, Linux systemd, nginx with auth_request, Python 3.11+, OpenSSH signatures, Docker and Compose v2+. Use a dedicated trusted host name where possible. Configure a verified TLS certificate, a private subnet and unshared service IDs. Verify personal folders are isolated and the accounts have /home/USERNAME. The host login service checks UGOS on loopback with the administrator-supplied certificate fingerprint. It discards passwords and NAS response tokens. The broker uses an eight-hour session and optional 30-day device tokens. Recovery codes expire after two minutes.

1. Review the source and host templates. Create a private copy of [example.json](example.json) outside the repo. Use the existing OS account names, stable lowercase IDs, independent UID values, verified UGOS certificate SHA-256, TLS paths and public release key. Prepare a root-owned Python dependency directory with webauthn==2.8.0 and cryptography==51.0.1 and dependencies. Pin a known base image and audit application dependencies for your installation. Only the designated media account requires read access to the video folders.
2. As administrator run `python3 -I -B deploy/house_apps/install.py /private/installation.json` on a fresh host path. This creates /etc/APP, persistent state, private recovery directories and systemd templates. APP below means your configured slug. No services start during this step. Never rerun over existing data. Validate nginx and the rendered units before enabling them.
3. Use the release procedure below. Run `DOCKER_BUILDKIT=0 python3 -I -B /etc/APP/update/companion.py /etc/APP/update --bootstrap v0.1.0-preview.1`. This verifies the signed bundle, builds locally and checks the first container. A private update/seed/TAG/ directory containing the same two signed assets can supply the first build if needed.
4. Enable and start APP-auth.socket, one APP-code@USERNAME.socket per member, APP-web.service, APP-update.path and APP-update.timer. Check login, account isolation, read-only mounts, preview, save, restart and recovery before inviting users. Keep real credentials, model files, databases, media and private configuration outside Git.
5. Back up the private state and configuration with writers stopped. Test restores separately. Before removing or reassigning a NAS account, stop its recovery socket and service, revoke its keys and remembered devices, remove the mapping in both broker and app configuration, and restart both services. Never reuse an application ID.

## HTTPS and reverse proxies

Set `origin` to the address people open in their browser, such as `https://gallery.example.test`. HTTPS defaults to port 443. Include the port for a nonstandard public listener. The installer normalizes an explicit `:443` to the portless origin.

- **Direct HTTPS** uses `ip`, `cert` and `key`. The generated nginx listener terminates TLS on the origin port.
- **Local reverse proxy** uses a `reverse_proxy` object with `listen_ip`, `listen_port` and `trusted_ip`. The first two specify the private HTTP listener. The last is the single source address nginx sees from the proxy. Terminate TLS at the proxy, preserve the public Host header and set X-Forwarded-For to the client address. Restrict the private listener to the proxy. The template checks the connecting peer before applying the LAN policy to the forwarded address.

Use a consistent origin for sign-in and app requests. Test login, saving a draft and opening the updates page through the public-facing URL. Keep actual host names, addresses and certificates in private installation files.

## Releases

Keep a dedicated Ed25519 signing key on the release machine. Distribute its public key independently. From a clean checkout after testing, substitute your app slug, tag and key path.

~~~sh
python deploy/house_apps/package_release.py v0.1.0-preview.1 --app peanut-gallery --key ~/.ssh/peanut-gallery-release
gh release create v0.1.0-preview.1 dist/v0.1.0-preview.1/app.json dist/v0.1.0-preview.1/app.json.sig --target "$(git rev-parse HEAD)" --prerelease --notes-file notes.md
~~~

Keep published tags and assets immutable. Stable tracks vX.Y.Z. Preview includes vX.Y.Z-preview.N. Manual waits for installation approval. Automatic checks occur about every 15 minutes. The host verifies the app-specific signature, version and file allowlist. It tests the candidate without production mounts, waits for idle, gates traffic and restores the previous image on failed health checks. Retain both images. Rollback selects Manual and cannot undo schema changes. Host services, dependencies, build inputs and storage migrations require separate administrator review. The first release has no prior image to restore.


## Checking the deployment

Use the installed check script with synthetic accounts to verify the broker, device rotation, channel selection and rollback without touching live data. From /etc/APP run the following as root. It loads the protected companion first and drops privileges before testing. Choose a valid dedicated unprivileged UID and GID if 65534 is not available.

~~~sh
python3 -I -B -c 'import runpy,os; test=runpy.run_path("check.py"); os.setgroups([]); os.setgid(65534); os.setuid(65534); test["verify"]()'
~~~

Check the HTTPS root redirects anonymous visitors to /login. The gallery and update APIs should reject unsigned requests. Verify member sign-in, administrator controls, private save and family sharing with test accounts in a separate instance. Never put a real recovery code or password in a log.

The login page defaults to NAS password sign-in. Passkey controls are disabled. A host operator can opt in after verifying their browser and HTTPS origin by changing the login page passkeys meta tag to enabled. Existing registered keys and device sessions are preserved.
