# Custom resource development and replacements

The integration supports standalone custom resources in vanilla mode and replacements for official Foundations resources. A matching resource name does not prove that a replacement is compatible.

## Standalone resources

Place a standalone resource as a direct child directory of the instance's `resources/` directory. Vanilla custom resources must not use the reserved `hmp-*` namespace. Include a valid ArcaneMP resource manifest, entry point, dependency declarations and client assets using the current ArcaneMP resource format. Do not put secrets in the resource source tree.

Run **General — Apply Configuration** through AMP **Status → Update** before starting. The integration validates resource directories and declared dependencies where it can; ArcaneMP remains responsible for its own runtime loading and script behavior.

## Replacing a Foundations resource

1. Implement the replacement in a separate instance-relative directory, outside `resources/` and `foundations-disabled/` (for example, `custom-resources/my-hud`).
2. Follow the official version-pinned interface for the resource being replaced: preserve required exports, events, configuration shape, dependencies, startup ordering, client scripts and delivered files.
3. Declare the replacement path in the matching `… custom replacement path` field under **03 Framework → Foundations**.
4. Select the official resource toggle according to the replacement mode supported by the template, then choose **General — Apply Configuration** and run AMP **Status → Update**.
5. Resolve every reported missing dependency or interface declaration. Test with disposable data and a client before production use.

The adapter verifies path containment and declared manifest contracts but cannot establish semantic or behavioral equivalence. Developers must document the target official version and the interface they implement.

## Preservation and updates

The helper does not overwrite custom replacement source directories during Foundations updates. Official resources stay pinned as one release set; custom source stays instance-owned. Disabling Foundations parks official resource directories outside active discovery and preserves replacement sources. Do not manually move active or parked resources while an update is running. Keep independent backups of custom source and player/database data.


