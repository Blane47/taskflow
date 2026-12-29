# Runbook: a live credential was pushed to a public repository

| | |
|---|---|
| Trigger | A working secret (cloud access key, API token, database password) is found in a commit that has been pushed, here to a public GitHub repository about 20 minutes ago |
| Severity | High until the credential is revoked; then by what the audit log shows |
| Owner | Whoever finds it starts the runbook. The repository owner is incident commander until a security lead takes over |
| Related | `sessions/s01-version-control` Step 1.6 (deleted secret still in history), Session 3 Step 3.3 (secret in an image layer) |

## Principle

The credential is compromised from the moment it was pushed. Public GitHub is scanned continuously by bots that harvest keys, so assume someone else already has it. **Every copy is out of our control except the provider's switch that makes the key stop working.** So the order is: kill the key, find out what it did, clean up, then prevent the next one.

## Steps, in priority order

### 1. Revoke or deactivate the credential at the provider (target: within 15 minutes of discovery)

For an AWS access key:

```bash
aws iam update-access-key --user-name <user> --access-key-id <AKIA...> --status Inactive
```

Delete it with `aws iam delete-access-key` once step 3 has the audit trail. For other providers, use the console's revoke or regenerate button.

**Why first:** this is the only step that protects every copy at once: clones, forks, caches and whatever a scanner already took. Every minute the key stays live is a minute it can be used. Twenty minutes have already passed. Do not wait for permission, a meeting or a history rewrite. Deactivating rather than deleting first keeps the key ID for the audit search and allows a quick re-enable if something critical breaks. If the provider has already attached a quarantine policy or sent an alert, that limits the damage but does not replace revocation.

### 2. Issue a replacement and update what legitimately used the old key

Create a new credential with the **least privilege** the workload needs, store it in the secret store (GitHub Actions secrets, AWS Secrets Manager, or a Kubernetes Secret, never in the repository), and redeploy the services that used it.

**Why second:** revocation will break whatever depended on the key. Restoring service is the next priority, but only with a credential that has never been exposed. Doing this after step 1, not before, means the window in which the leaked key works is not extended while the new one is being set up.

### 3. Assess the blast radius from the provider's audit logs

- AWS: CloudTrail, filtered by the leaked key:

  ```bash
  aws cloudtrail lookup-events \
    --lookup-attributes AttributeKey=AccessKeyId,AttributeValue=<AKIA...> \
    --start-time <time of the push>
  ```

  Check **every region**. Look for new IAM users, keys, roles or policies (persistence), new EC2 instances or GPU capacity (crypto-mining), S3 `GetObject`/`ListBucket` on sensitive buckets (data theft), and changes to logging itself (`StopLogging`, `DeleteTrail`).
- Check billing and usage anomalies for the period since the push.
- Note the key's permissions: what it *could* have done defines what must be checked.

**Why here:** revocation stops future use, but not anything already done. An attacker who created a second IAM user with the key still has access after the key is deleted. The audit log is the only evidence of what happened, and it decides whether this is "a key was exposed" or "customer data was accessed", which changes who must be told.

### 4. Contain anything found

Delete or disable any resources, users, keys or roles the attacker created; revoke their sessions; snapshot affected systems for evidence before cleaning them; restore changed data from backups.

**Why:** step 1 only closed the original door. Anything created through it is a new door.

### 5. Notify

- Immediately: the security lead or repository owner, and the teammate who pushed it (blameless: the process allowed it).
- The provider's support, if abuse is found (for example to dispute charges).
- If step 3 shows personal or customer data was accessed: management and legal, who decide on notifying customers and regulators within the applicable deadlines.
- Keep a timeline from the start: push time, discovery, revocation, findings. It is needed for the review and any notification.

**Why:** the people who own the affected systems and obligations must decide, and late notification is often worse than the leak.

### 6. Remove the secret from the repository history

Only now, and only as hygiene:

```bash
# on a fresh mirror clone
git clone --mirror https://github.com/<owner>/<repo>.git
cd <repo>.git
printf 'AKIA...==>REMOVED\n' > ../replacements.txt
git filter-repo --replace-text ../replacements.txt   # or --invert-paths --path <file>
git push --force --mirror
```

Pushing the rewrite means temporarily allowing force pushes on the protected branch, then restoring the protection. Everyone must re-clone, because their old clones still contain the secret and would push it back. Ask GitHub Support to remove cached views of the old commits and to clear pull request references, which a rewrite does not touch.

**Why history rewriting is not the first action:** it does not make the key stop working. It is slow (mirror clone, rewrite, coordinate force pushes through branch protection, every collaborator re-clones), and the key stays valid throughout. It removes one copy, ours, of a secret that has already been copied.

**Why it is not sufficient on its own:** in Session 1 a fake key was committed to this repository and removed in the next commit. `git log -p --all -S 'sk-live' | grep -c 'sk-live'` still printed `2`: deleting a file does not remove it from history. A rewrite fixes that in our repository, but copies remain in:

- every clone and fetch made since the push, including CI runners and their caches;
- forks, which are separate repositories that our rewrite does not change;
- GitHub's own storage: old commits stay reachable by hash, and in pull request refs, until GitHub removes them;
- third-party mirrors, archives and the scanners that harvested it;
- **container images**: in Session 3 the naive image, built with `COPY . /app` and no `.dockerignore`, contained `.git`, and the same search inside the image also printed `2`. Any image built and pushed from the leaky commit must be deleted from the registry too.

Only revocation (step 1) covers all of these.

### 7. Prevent the next one

- **Pre-commit secret scanning:** this repository runs gitleaks v8.30.1 as a pre-commit hook (since commit `0a86790`). It is the cheapest catch, before anything leaves the laptop.
- **Do not rely on it alone.** In our Session 1 test the hook **did not** flag the fake key `sk-live-FAKE-1234567890` (low entropy, no known format; the hook printed `Passed`), but **did** flag a realistic AWS access key (rule `aws-access-token`). Scanners recognise known formats and random-looking strings, so a pass is not proof. Hooks can also be skipped with `--no-verify` or simply not installed.
- **Scan in CI as well:** a gitleaks job over the pushed commits, as a required status check, so the scan cannot be skipped. Turn on GitHub secret scanning and push protection, which block known token formats at `git push`.
- **Remove long-lived keys:** CI should get short-lived cloud credentials through OIDC instead of stored keys, so there is nothing durable to leak.
- **Keep secrets out of the tree:** `.env` and `.env.*` are in `.gitignore` (Session 1), and `.git`, `.env` and `.env.*` are in `.dockerignore` (Session 3). The Step 1.6 leak needed `git add -f`, which is exactly how real leaks bypass ignore files.

### 8. Review

Within a week, hold a blameless post-incident review: timeline, how the key got into the commit, why the hook did not stop it, time from push to revocation, and actions with owners. Record it as a post-mortem.

## Note on this repository

The key in commits `33f8dbd` and `50d1549` (`API_KEY=sk-live-FAKE-1234567890`) is **fake and intentional**: it is the evidence for the Session 1 Step 1.6 experiment. It was never a working credential, so it was not revoked, and the history was deliberately not rewritten.
