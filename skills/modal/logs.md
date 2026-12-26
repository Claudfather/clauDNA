Invoked by /claudna:modal in logs mode — pre-flight (contract §4) has already run; the remaining args name the app, container ID, or environment to fetch logs for.

# Logs

Read existing app and container logs only. Never start a run, deploy, open a shell or execute commands in a container to produce more evidence.

## Step 1: Identify Target

Determine what to fetch logs for.

**List deployed apps:**
```bash
modal app list --json
```

**List running containers:**
```bash
modal container list --json
```

If the remaining args specify an app name, container ID, or environment, use that. Otherwise, ask which app the user wants logs for.

## Step 2: Fetch Logs

**App-level logs (streams while app is active):**
```bash
modal app logs <app-name>
```

**App logs with timestamps:**
```bash
modal app logs <app-name> --timestamps
```

**App logs in a specific environment:**
```bash
modal app logs <app-name> --env <environment>
```

**Container-level logs (specific container):**
```bash
modal container logs <container-id>
```

**Container logs with timestamps:**
```bash
modal container logs <container-id> --timestamps
```

For an active run or deployment, follow its existing app or container logs above. If the user wants a new deployment, direct them to the `deploy` verb of `/claudna:modal`, which asks for confirmation. Stay in logs mode.

## Step 3: Debug Deeper

If app-level logs aren't enough, investigate individual containers.

**List running containers for the app:**
```bash
modal container list --json
```

**Get specific container logs:**
```bash
modal container logs <container-id> --timestamps
```

## Common Investigations

**GPU OOM detection:**
Match CUDA memory errors to container termination events. If utilization is missing, ask the user for existing GPU metrics from the same time window.

**Heartbeat timeout diagnosis:**
Compare the last log entry with the timeout timestamp. Ask for a redacted profile if one is available before attributing the delay to a blocked thread.

**Function initialization failures:**
Check app logs for import errors, missing dependencies, or secret access failures:
```bash
modal app logs <app-name> --timestamps
```

**Cold start analysis:**
Look for container startup events in logs — compare startup times across containers. Check if `min_containers` is configured to prevent cold starts.

**Volume access issues:**
```bash
modal volume ls <volume-name>
```
Verify the volume exists and has expected contents.

**Secret access issues:**
```bash
modal secret list --json
```
Verify the secret exists in the correct environment. Don't display values.

## Step 4: Present Results

Format log output clearly:
- Group by severity (errors first, then warnings, then info)
- Highlight container termination events (OOM, heartbeat timeout)
- Report GPU utilization only when the available evidence includes it
- Note any patterns (recurring errors, degrading performance)
- If logs are empty or the app has no recent activity, say so
- Suggest next steps based on what the logs show

## Missing evidence

Ask the user for redacted debug output or a traceback from an independently authorized run. If none exists, report what remains unknown.
