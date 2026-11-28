# Academy source audit and installation

The source is [`Reissmc/ArcaneMP-Academy`](https://github.com/Reissmc/ArcaneMP-Academy). The integration keeps the reviewed immutable commit recorded in `academy-resources.json`; it does not follow an arbitrary branch head. The repository currently has no published license. The adapter therefore requires a separate operator authorization before install or update and does not grant permission to use or redistribute upstream code.

The source catalog includes 30 modular resources. `academy-management` remains excluded after a security review. The integration verifies the selected module paths, manifests, declared hard dependencies, executable script paths, and client assets. Upstream inferred references are co-selection requirements because the package manifests do not declare all behavioral edges. Neither the source audit nor the manifest checks prove live ArcaneMP scripting API compatibility or multiplayer behavior.

## Installation

1. Read the upstream repository and establish that you have permission to use the source.
2. Confirm the Academy source authorization in AMP.
3. Select **Academy** in **03 Framework → Install**. Choose modules in the **Academy** tab and configure the database if the selected modules need it.
4. Save and run **General — Apply Configuration** in **AMP Status → Update** while the server is stopped.
5. Review the report at `resource-manager/status.json` and `resource-manager/STATUS.md` before starting.

The existing reviewed commit remains pinned until a newer commit is separately audited and intentionally added to the catalog. New upstream commits are reported as available for review, not installed. Updates retain the inactive state when Academy is not selected. Install/rollback snapshots retain local JSON configuration and data, but do not back up or reverse database changes.

Use **Academy — Validate**, **Academy — Rollback**, **Academy — Remove**, and the broader Frameworks operations from the maintenance enum. Removal archives managed module code and local data/configuration. To retain the source while deactivating it, switch modes and Apply Configuration; the package is parked without being deleted.

The Academy package may coexist on disk with Foundations. Mixed activation is subject to the specific pairwise restrictions in [Mixed resource compatibility](MIXED-FRAMEWORKS.md); installation alone is not a compatibility claim.
