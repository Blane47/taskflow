# Kubernetes failure catalogue (TC 5.1)

Each failure was created on purpose on the kind cluster (Kubernetes v1.37) on 2026-12-27, in a
throw-away `failures` namespace. The manifests are in the lab notes
(`sessions/s05-kubernetes/failures.yaml`); full command output is in
`sessions/s05-kubernetes/evidence/tc5.1-failures.txt`.

| State | How it was caused | First command | What identifies it | Root cause in one line |
|---|---|---|---|---|
| **ImagePullBackOff** | Pod uses `taskflow:9.9.9`, a tag that was never built or loaded into kind | `kubectl describe pod` | Status `ErrImagePull`, then `ImagePullBackOff`; event `Failed to pull image "taskflow:9.9.9": ... "docker.io/library/taskflow:9.9.9": pull access denied, repository does not exist` (an unqualified name means Docker Hub) | The image reference does not exist where the node looks for it (wrong tag, wrong registry, not `kind load`-ed, or a missing pull secret). |
| **CrashLoopBackOff** | Command `python -m src.wroker` (typo) | `kubectl logs <pod> --previous` | Status `Error` → `CrashLoopBackOff`, restart count climbing, back-off growing; the log says `No module named src.wroker` | The process exits as soon as it starts, so the kubelet restarts it with exponential back-off (10 s, 20 s, … up to 5 min). |
| **OOMKilled** | Container allocates 300 MiB under a 64 MiB memory limit | `kubectl describe pod` / `kubectl get pod -o jsonpath='{..lastState.terminated}'` | `lastState.terminated.reason: OOMKilled`, `exitCode: 137` (128 + SIGKILL 9) | The container used more memory than its limit, so the kernel's OOM killer ended it; raise the limit or fix the memory use. |
| **Pending (unschedulable)** | Pod requests 64 CPUs | `kubectl describe pod` (Events) | `FailedScheduling: 0/3 nodes are available: 1 node(s) had untolerated taint(s), 2 Insufficient cpu` | No node can satisfy the pod's requests (or its taints, affinity, or an unbound PVC), so the scheduler never places it. |
| **Service with no endpoints** | Service selector `app: wbe`, pod label `app: web` | `kubectl get endpointslices -l kubernetes.io/service-name=<svc>` then compare `svc .spec.selector` with `pods --show-labels` | Pod `Running 1/1`, but the Service's EndpointSlice lists no addresses | The Service's selector matches no ready pod: a label typo, as here, or every matching pod failing readiness. |

## Notes from doing it

- **`kubectl logs --previous` could not read the crashed container's log** on this kind version
  (`unable to retrieve container logs`), because the container lived for only a few milliseconds. Running
  the same command once, attached (`kubectl run -i --rm --restart=Never ...`), shows the error at once.
  Kubernetes tells you *that* it crashes; only the application's own output tells you *why*.
- **EndpointSlices list not-ready addresses too.** During the probe experiment (Session 5, Part C) the
  slice still showed three IPs while every pod was failing readiness; `kubectl get endpoints` (deprecated
  since v1.33, but still served) showed none. Check the slice's `conditions.ready`, or
  `kubectl describe endpointslice`, before concluding a Service has endpoints.
- `kubectl get pods` shows `OOMKilled` and `Error` as the status only between restarts; a few seconds later
  it says `CrashLoopBackOff` for both. The reason lives in `lastState.terminated`.
