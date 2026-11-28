# Mixed Framework Investigation

AMP exposes `Mixture (Experimental)` in **03 Framework → General** for an explicit selection, but the helper rejects it before changing files or starting the server. There is no reviewed combination that is safe to enable today.

The Foundations and Academy stacks both provide overlapping character/player systems, UI, inventory/economy, menus and administration. Static manifests and documentation are insufficient to prove that their event names, exports, client assets, data ownership, load behavior or SQL/JSON persistence can coexist. The runtime aborts on actual declared dependency cycles; inferred event integrations cannot safely be converted into loader order. There is no live mixed-mode test.

To unblock a future combination, record the exact ArcaneMP release and resource commits; inspect `resourceDependencies`, exports, client asset manifests, duplicated providers, event handlers and persistence; validate start order and player joins on an isolated instance; test each client UI and save/restart cycle; and add a named allow-list of the reviewed combination to tests. Do not enable two full frameworks at once. No framework files or player data are removed by selecting Mixture; validation fails closed.

