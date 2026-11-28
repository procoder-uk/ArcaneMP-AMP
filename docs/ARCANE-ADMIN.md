# Arcane Admin configuration

The AMP category `04 Arcane Admin` is a shortcut for the one supported global administrator bootstrap secret, not an administration panel. The Generic Module manifest has no supported dynamic shared field binding. The hmp-admin enable toggle remains inside **03 Framework → Foundations**, and academy-admin remains a module toggle inside **03 Framework → Academy**. They are intentionally not duplicated in a second category where AMP values could diverge.

`AdminBootstrapSecret` retains its existing AMP field identifier and is now shown under Arcane Admin. It is optional for vanilla. When hmp-admin is selected, a supplied value must be at least 16 bytes. Set a unique high-entropy value, protect AMP access, and do not place it in command-line arguments, registry files, screenshots, or reports. The helper passes it only in the server environment and removes it if hmp-admin is not active.

The pinned Academy `academy-admin` module is upstream administration functionality, but the reviewed source does not provide a verified AMP-facing user/role management API. `academy-management` remains blocked due to unsafe hard-coded administrator behavior and missing whitelist dependencies. This project does not invent role commands, account tables, Discord integration, moderation controls, or administrator APIs. Use only documented resource console commands and test them with a non-admin account before production.

No single cross-framework administration provider has been audited. Mixture mode remains blocked, so hmp-admin and academy-admin cannot be combined. Custom administration packages may be registered as custom resources only after source review, and registry metadata does not prove their permissions are safe.

