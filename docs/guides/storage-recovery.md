# Object Storage recovery

The Resource Plane records interrupted storage creation and deletion in its System Database. Retry creation with the same Resource Plane Project, bucket name, endpoint, and region to resume it; generated credentials remain stable across retries and process restarts. Retry deletion with the same storage identifier. Recovery does not run in a background job.

A storage is published only after its bucket, ownership marker, and credentials are verified. Incomplete creations do not appear in normal storage listings. An incomplete deletion remains visible with **Retry deletion** available; credential retrieval and Object Browser access remain disabled until deletion completes. The original typed-name confirmation still applies to deletion retries.

## Inspect an interrupted operation

Errors include the storage operation identifier. Inspect its non-secret fields in the System Database:

```sql
SELECT id, project_id, bucket_name, endpoint, region, kind, stage, last_error,
       ownership_token, created_at, updated_at
FROM storage_operations
WHERE id = '<storage-operation-id>';
```

Ordinary network, configuration, reload, and metadata errors can be corrected and followed by the same create/delete request. The authoritative credential file is `DATA_DIR/seaweedfs/s3.json` when `DATA_DIR` is configured; otherwise the lifecycle resolves the running SeaweedFS container's `/data` directory bind. It does not write speculative copies in other directories. The configured Storage Admin Credentials must already be present in this file. A failed reload or verification retains the operation even if the file was successfully written.

## When ownership needs repair

New buckets carry a `software-factory-storage` ownership tag. Applications changing bucket tags must preserve this tag; replacing the entire tag set without it requires operator repair before later lifecycle changes.

A crash after bucket creation but before writing its ownership tag can leave an existing bucket whose ownership is uncertain. The lifecycle refuses to adopt or delete that bucket automatically. Pause competing management activity and compare the operation, the bucket's `software-factory-storage` tag, and independent provisioning evidence. Do not infer ownership from the bucket name, possession of admin credentials, or absence from normal listings.

Only after ownership is independently established may an operator restore the matching ownership tag, preserving other bucket tags, and retry the operation. If ownership cannot be established, leave the conflicting bucket untouched and resolve the name conflict through the operator who owns it. Never remove journal rows merely to silence an error: they retain the credentials and progress needed for recovery. Do not expose `access_key_id` or `secret_access_key` from the journal in logs or support requests.

A bucket recreated after the original's confirmed deletion also requires operator repair. Retrying the old deletion will not remove the replacement.

## Deployment and verification

Apply migration `0002_storage_lifecycle` through the existing bootstrap migration path. Drain old web and stdio MCP management processes before the first cutover; all lifecycle writers must use the shared coordination interface. Existing completed storage records keep their existing credentials and do not require ownership tags retroactively. Database provisioning is unchanged.

Run the storage file/engine checks from the web workspace:

```bash
pnpm --dir resource-plane/apps/web exec tsx --test tests/storage-engine.test.ts
```

The recovery and independent-process tests require `STORAGE_TEST_DATABASE_URL` pointing to a disposable PostgreSQL database. They apply the real migrations in a fresh isolated schema and remove that schema afterward; they never use the application's `DATABASE_URL` implicitly:

```bash
pnpm --dir resource-plane/apps/web exec tsx --test tests/storage-lifecycle.test.ts
```

The optional real SeaweedFS check additionally uses `STORAGE_TEST_S3_ENDPOINT`, `STORAGE_TEST_S3_CONFIG`, and `STORAGE_TEST_S3_CONTAINER`. Supply a dedicated test container and credential file initialized with the test admin identity from the fixture, never a production endpoint or file:

```bash
pnpm --dir resource-plane/apps/web exec tsx --test tests/storage-live.test.ts
```

See [the architecture decision](../adr/0101-recoverable-object-storage-lifecycle.md) for the ownership and retry trade-offs.
