# Mixed resource compatibility

Mixed is a supported selection mode. Choose it on **03 Framework → Install**, then select Foundations, Academy, and/or Custom Resources. The adapter installs and retains packages independently from activation, validates declared resource dependencies, and blocks the known duplicate-provider pairs below before activation.

| Academy resource | Conflicting Foundations resource(s) | Reason in the static model |
| --- | --- | --- |
| `academy-characters` | `hmp-core`, `hmp-characters` | Duplicate character/player provider |
| `academy-inventory` | `hmp-inventory` | Duplicate inventory provider |
| `academy-ui`, `academy-menu`, `academy-chat` | `hmp-ui` | Duplicate interface, menu, or chat provider |
| `academy-admin` | `hmp-admin` | Duplicate administration provider |
| `academy-galleons`, `academy-clothes` | `hmp-banking`, `hmp-shops` | Duplicate economy provider |
| `academy-world` | `hmp-world` | Duplicate world provider |
| `academy-xp` | `hmp-progression` | Duplicate progression provider |
| `academy-sorting` | `hmp-houses` | Duplicate house sorting/provider |

The matrix is deliberately conservative and narrow. It combines the pinned Foundation catalog's resource roles with the pinned Academy source audit's module descriptions and inferred references. The Academy upstream manifests do not declare all of their behavioral dependencies; those edges are retained as selection requirements, not loader order. The adapter also checks actual manifest `resourceDependencies`, required files, scripts, client assets, and declared custom-resource compatibility. A pass means only that no known duplicate pair or declared dependency problem was found.

The helper does not establish that exports, events, player persistence, database schemas, spawn/progression flows, HUD behavior, client packaging, or simultaneous multiplayer sessions are compatible. Those areas require isolated live ArcaneMP/AMP testing with joins, saves, restarts, and each client UI. Until that evidence exists, the interface and status reports make no live-compatibility claim. Custom compatibility declarations are data supplied by source owners and do not constitute verification.

Both framework packages may be installed at the same time and kept inactive independently. Installation never activates a package by itself. Do not enable duplicate providers or treat “both installed” as “both compatible.” The `academy-management` module remains blocked by the Academy source security audit.
