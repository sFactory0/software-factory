# Launch Your First Sandbox

Complete [setup](prerequisites.md) first, including Modal authentication. On a Factory Host, Factory Settings → Host Defaults shows the generated sandbox SSH public key; rotate it to view the private key once for manual SSH. Direct CLI launches authorize `SSH_AUTHORIZED_KEY` or `~/.ssh/modal-sandbox.pub` and have no repository fallback.

## Launch from the Factory Dashboard

Open the Factory Dashboard. On an installed [Local Factory](../guides/local-factory.md), that is `http://127.0.0.1:3000`. Start a new sandbox from **Sandboxes**; each new sandbox runs T3 Code.

The dashboard displays each sandbox's connection details, and the Sandboxes page has a terminate action for when you are finished.

## Launch from the CLI (contributor alternative)

Installed Local Factory users can skip this section. Contributors can launch directly from a checkout:

```bash
modal-sandbox --name dev-box --no-cloudflare
```

The launcher creates a sandbox instance with a generated suffix, such as `dev-box-a1b2c3d4`, under the Modal App `dev-box`. Startup initializes an empty Git workspace at `/root/dev-box-a1b2c3d4` and starts SSH on internal port 2222. Python virtualenv setup is enabled separately by `--modal`.

Use the instance alias printed in the connection summary:

```bash
# Replace this sample alias with the one from your launch output.
ssh dev-box-a1b2c3d4

# Or use the sandbox ID with your authenticated Modal client.
modal shell <sandbox-id>
```

The CLI registers the generated SSH alias in `~/.ssh/config` unless `--no-ssh-config` is set. The hosted dashboard displays connection details; launching through the dashboard does not edit your laptop's SSH configuration.

## Run a web server

Start a server inside the sandbox, then forward it through SSH from your local machine:

```bash
ssh dev-box-a1b2c3d4 'python3 -m http.server 3000 --directory /root'
```

In a second local terminal:

```bash
ssh -N -L 3000:127.0.0.1:3000 dev-box-a1b2c3d4
```

Open `http://localhost:3000`. For public HTTPS, configure a Cloudflare tunnel token and route, then launch without `--no-cloudflare`; see [ingress](../architecture/ingress.md). Startup does not create a credential-free quick tunnel.

## Launch a repository with T3 Code and browser tooling

With GitHub access configured:

```bash
modal-sandbox --repo my-org/my-repo --no-cloudflare
```

Every new launch includes T3 Code on port `3775` and browser tooling. T3 Code uses its own Modal HTTPS endpoint and pairing URL, and the SSH alias is the sandbox instance name. T3 usage records persist on the **Factory Host** (`t3-usage/`) and sync over HTTPS into `/root/.t3-storage`, including for `--testing` launches. The store keeps usage records only, not conversation history. Snapshot restores keep the saved image as-is; a snapshot without T3 restores without it and the launch log reports its absence. See [snapshots](../architecture/snapshots.md#persistent-volumes), [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md), and [AI tooling](../guides/ai-tooling.md) for provider authentication.

## Stop the sandbox

Use its dashboard termination action, or run the management utility from the factory checkout:

```bash
python sandboxes/scripts/manage_sandboxes.py --all-apps --terminate <sandbox-id>
```

Continue with [runtimes](../architecture/runtimes.md), [snapshots](../architecture/snapshots.md), the [Factory Project workflow guide](../guides/project-workflows.md), or the [CLI reference](../guides/cli.md).
