# Jenkins stages: show the work, preserve the run

Use this when designing or changing a Jenkinsfile or its stage table. The
execution graph says what runs and under which conditions. The table helps an
operator find that work; changing a column is not a reason to change the graph.

## Name the work

A common shape is checkout → component builds → sync → deploy → check → cleanup.
Use only the operations the job actually performs. Give each built component a
short, recognizable name (for example, `api`, `frontend`, `worker`); `package`
is useful when the output is an installable package. A wrapper that **only**
groups parallel branches gets no separate display column. Keep the parallel
branches, their join, locks and failure/cancellation policy in Jenkins. If the
parent itself does work or fails, keep that work and its result discoverable.

## Keep dependencies and trigger scope

| Situation | Decision |
| --- | --- |
| Components build independently | Keep existing fan-out and show the components separately. A table can list them side by side; it does not require adding a dependency or serializing them. |
| A mobile step both builds and publishes, and release requires a healthy deployment | Keep the combined step **after a successful check**. Move only a demonstrably independent build beside or after the frontend build; keep publishing gated on both its artifact and the successful check. If the split cannot be verified, keep the combined step in place. |
| A small validation belongs with sync | Fold it in only if it still runs on the same triggers, under the same lock and before the same dependent actions. A maintenance-only selection must still reach its own validation, sync and configuration deployment without selecting an application build. A failed validation must still block what it protected. |

Declarative [`post` is optional](https://www.jenkins.io/doc/book/pipeline/syntax/#post).
Do not add an empty or no-op block. Preserve actual finalizers, including
cleanup, archiving, failure/abort handling, and publishing a candidate on its
original condition. Moving an `always` action to a last ordinary stage loses it
on earlier failure or abort. A table may hide the synthetic
`Declarative: Post Actions` column; leave the raw run, status and logs accessible.
HTTPS routing and [Stage View](https://plugins.jenkins.io/pipeline-stage-view/)
customization belong to the project; the Skill does not install a view or proxy.

Verify the part that changed. For a Jenkinsfile edit, use the project's native
validator and compare the affected run paths (e.g. independent builds, failed
check, abort or maintenance-only selection). For a view-only edit, compare the
rendered table with the same run's recorded stages and logs. Neither requires
starting a production build just to check the layout.
