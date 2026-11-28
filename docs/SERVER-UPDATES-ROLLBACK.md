# Server updates and rollback

AMP Generic Module templates do not provide a documented extension point for arbitrary per-template buttons or live status fields. This integration uses AMP's native **Status → Update** action and a configuration selector in **Server and Framework Updates**.

## ArcaneMP runtime

1. Obtain the official Linux ZIP from ArcaneMP's Discord.
2. Upload it through the instance's AMP File Manager to the `GenericApplication/` application root, such as `uploads/server-linux.zip`.
3. Set **Getting Started → Install Server → Uploaded ArcaneMP Linux ZIP path** and optional official SHA-256. Select **Install / Update ArcaneMP from uploaded ZIP** under **Server and Framework Updates**.
4. Save, then click **Status → Update**. Review logs for archive validation, staged install and the detected runtime fingerprint.
5. Use **Rollback ArcaneMP runtime** followed by **Status → Update** if the imported runtime needs to be reverted.

The old executable and supporting runtime libraries are backed up before replacement. Transactions are serialized per instance, interrupted swaps are recovered before subsequent work, and the helper never executes the archive. If ArcaneMP does not publish an official archive digest, the optional checksum confirms file integrity only if supplied by a trusted announcement; it cannot independently prove publisher authenticity.

## Foundations

Choose **Update Foundations** to check official releases against the pinned catalog and runtime compatibility, validate the resource set, ensure sufficient space, and preserve module selections/replacements. The server must be stopped. When database backup is enabled (default), `mysqldump` and configuration backups are required before replacing a previously installed pack. The helper validates database connectivity before beginning the update.

Choose **Rollback Foundations code** to restore a retained code pack. This does not reverse database migrations. Restore the matching SQL backup separately if the schema also needs to be returned to its prior state. Keep the server stopped during updates and rollback.

The automatic update control remains off by default. The catalog currently pins only the release whose manifests and archive digest have been checked. New upstream versions are refused until a compatible catalog and integrity pin are reviewed and added.

For all operations: save the selected AMP settings, use the normal **Status → Update** action, then review console output. Never run the helper as root or operate on another AMP instance's files.

