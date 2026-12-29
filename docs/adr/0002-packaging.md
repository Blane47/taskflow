# ADR 0002: Package TaskFlow as a Helm chart; keep Kustomize for the raw base

| | |
|---|---|
| Status | Accepted |
| Date | 2026-12-29 (Session 7, TC 7.1) |
| Applies to | `charts/taskflow` (Helm) and `deploy/base` + `deploy/overlays` (Kustomize) |

## Context

TaskFlow runs in three environments (dev, staging, prod) that differ in a handful of values:
replica count, whether there is an HPA and a PDB (not in dev), resource sizes, log level, host name,
and which image digest runs. Copying the YAML per environment is where drift starts, so the
difference has to be expressed as data on top of one definition.

I built the same three environments both ways and compared them on real changes
(evidence: `sessions/s07-helm-promotion/evidence/tc7.1-kustomize.txt`, `lint-render.txt`):

- **Helm**: `charts/taskflow`, one `values.yaml` (also staging) plus `values-dev.yaml` and `values-prod.yaml`.
- **Kustomize**: the Session 5–6 manifests as `deploy/base`, with overlays `deploy/overlays/{dev,staging,prod}`.

| Criterion | Helm | Kustomize |
|---|---|---|
| **One-line change** (prod `maxReplicas` 20 → 25) | `maxReplicas: 20` → `25` in `values-prod.yaml`: reads as a setting | `- { op: replace, path: /spec/maxReplicas, value: 20 }` → `25`: reads as an edit to a document; the reviewer has to know which object the patch targets |
| **Distribution to another team** | A versioned package (`taskflow-0.1.0`) with a documented values contract; consumers set values, never touch templates; `helm list`, `history`, `rollback` per release | Consumers copy or reference the base and write their own patches against our internal YAML structure, so any rename on our side can break their patches |
| **Debugging a template error** | Fails loudly and precisely: `parse error at (taskflow/templates/zz-bad.yaml:2): unclosed action` | Plain YAML, so there is little to break, **but** a wrong patch path is silent: `/spec/replica` instead of `/spec/replicas` built with exit code 0, added an unknown field `replica: 1` and left `replicas: 3`. Only the API server's strict decoding (`unknown field "spec.replica"`) caught it at apply time |
| **Conditional resource** (HPA and PDB only outside dev) | `{{- if .Values.autoscaling.enabled }}`, and the Deployment omits `replicas` when the HPA owns it | No conditionals: the dev overlay has to *delete* the HPA and PDB with `$patch: delete` and patch `replicas` back in |
| Learning cost / indirection | Go templates, `nindent`, helpers: harder to read than plain YAML | Plain YAML end to end; `kubectl apply -k` needs no extra tool |

## Decision

1. **The deployable artefact is the Helm chart** `charts/taskflow`. Every environment installs the
   same chart version with its values file, and the image is selected by **digest** set at promotion
   time (`--set image.digest=…`, or `values-dev.yaml` written by CI), never by rebuilding.
2. **Reviewers see rendered output, not just source.** CI lints and renders every environment,
   validates the result against the Kubernetes schemas (kubeconform), and posts a `helm diff`
   against what `main` would install on every pull request (TC 7.2).
3. **The Kustomize overlays stay** as the raw, readable form of the same system, used for the labs'
   `kubectl apply -k` work and as a cross-check, but they are not what environments are promoted with.

## Consequences

**Positive**
- Environment differences are a few lines of values, so a prod-only change is obvious in review.
- Conditionals (HPA, PDB, Ingress TLS, in-cluster datastores) are explicit and tested in CI for all three environments.
- Releases have history and one-command rollback (`helm rollback taskflow-prod 1`, tested: revision 3 "Rollback to 1").
- One artefact, promoted by digest: dev and prod ran the identical image `sha256:0c71…d433` in Session 7.

**Negative**
- Templates are harder to read than the YAML they produce, and whitespace mistakes (`indent` vs `nindent`) are a real class of bug; `helm template` and the CI render step exist to catch them.
- A values contract is an API: renaming a value breaks every environment file and any other team's overrides, so it needs versioning discipline (chart `version` bumps).
- Helm owns the release state in cluster Secrets; changing resources outside Helm (`kubectl edit`) creates drift that the next upgrade silently overwrites. Session 15 (Argo CD) is where that gets enforced.
- Two representations of the same system now exist (chart and overlays) and can drift apart. If the overlays stop being useful they should be deleted rather than left stale.

## Alternatives considered

- **Kustomize only.** Simpler tooling and no templating, but no conditionals, silent patch-path mistakes and no packaging for other teams; rejected as the promotion mechanism.
- **Copy-pasted YAML per environment.** Rejected: exactly the drift this ADR exists to prevent.
- **Helm with Kustomize as a post-renderer.** Useful for patching third-party charts we don't own; unnecessary for a chart we write ourselves.
