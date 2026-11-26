import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { S3Client, HeadBucketCommand, ListObjectsV2Command, DeleteObjectsCommand, DeleteBucketCommand } from "@aws-sdk/client-s3";
import { FileStorageIam } from "../services/storage/_iam";
import { SeaweedStorageEngine } from "../services/storage/_engine";
import type { StorageOperation } from "../services/storage/_types";
import { testAdmin } from "./storage-lifecycle/engine";

const operation: StorageOperation = {
  id: "00000000-0000-4000-8000-000000000001", projectId: "00000000-0000-4000-8000-000000000002",
  bucketName: "managed-bucket", accessKeyId: "managed-key", secretAccessKey: "managed-secret",
  ownershipToken: "00000000-0000-4000-8000-000000000001", identityName: "managed-identity",
  endpoint: "http://localhost:8333", region: "us-east-1", createdAt: new Date(),
  kind: "create", stage: "bucket_created", lastError: null,
};
const adminIdentity = { name: "admin", credentials: [{ accessKey: testAdmin.accessKeyId, secretKey: testAdmin.secretAccessKey }], actions: ["Admin"] };
const errorNamed = (name: string) => Object.assign(new Error(name), { name });

function engineWith(send: (command: unknown) => Promise<unknown>) {
  const iam = { grant: async () => {}, revoke: async () => {} };
  return new SeaweedStorageEngine(iam, () => ({ send, destroy() {} }) as unknown as S3Client, async () => {});
}

test("authoritative IAM publication preserves unrelated identities and revokes only the owned key", async () => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "factory-iam-"));
  const target = path.join(directory, "s3.json");
  const shared = { name: "shared", actions: ["Read:managed-bucket"], credentials: [
    { accessKey: "managed-key", secretKey: "managed-secret" }, { accessKey: "foreign-key", secretKey: "foreign-secret" },
  ], custom: "preserve" };
  const config = { identities: [adminIdentity, shared], accounts: [{ id: "foreign-account" }] };
  let reloads = 0;
  const iam = new FileStorageIam(async () => target, async () => { reloads++; }, () => testAdmin);
  try {
    await fs.writeFile(target, JSON.stringify(config));
    if (process.getuid?.() === 0) await fs.chown(target, 1000, 1000);
    const owner = await fs.stat(target);
    await iam.revoke(operation);
    const after = JSON.parse(await fs.readFile(target, "utf8"));
    assert.deepEqual(after.identities[0], adminIdentity);
    assert.deepEqual(after.identities[1], { ...shared, credentials: [shared.credentials[1]] });
    assert.deepEqual(after.accounts, config.accounts);
    const published = await fs.stat(target);
    assert.equal(published.mode & 0o777, 0o600);
    assert.equal(published.uid, owner.uid);
    assert.equal(published.gid, owner.gid);
    await iam.grant(operation);
    await iam.grant(operation);
    const granted = JSON.parse(await fs.readFile(target, "utf8"));
    assert.equal(granted.identities.filter((id: { name: string }) => id.name === operation.identityName).length, 1);
    assert.equal(reloads, 3);
    assert.deepEqual((await fs.readdir(directory)).sort(), ["s3.json"]);
  } finally { await fs.rm(directory, { recursive: true, force: true }); }
});

test("invalid authoritative configuration fails closed and reload errors propagate", async () => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "factory-iam-invalid-"));
  const target = path.join(directory, "s3.json");
  let reloads = 0;
  const iam = new FileStorageIam(async () => target, async () => { reloads++; throw new Error("Docker rejected SIGHUP"); }, () => testAdmin);
  try {
    await assert.rejects(iam.grant(operation), /ENOENT/);
    await fs.writeFile(target, "invalid json");
    await assert.rejects(iam.grant(operation));
    assert.equal(await fs.readFile(target, "utf8"), "invalid json");
    await fs.writeFile(target, JSON.stringify({ identities: [] }));
    await assert.rejects(iam.grant(operation), /admin credentials/);
    assert.equal(reloads, 0);
    await fs.writeFile(target, JSON.stringify({ identities: [adminIdentity] }));
    await assert.rejects(iam.grant(operation), /Docker rejected/);
    assert.equal(reloads, 1);
    assert.equal(JSON.parse(await fs.readFile(target, "utf8")).identities.length, 2);
  } finally { await fs.rm(directory, { recursive: true, force: true }); }
});

test("a matching bucket action is insufficient authority to revoke a foreign identity", async () => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "factory-iam-foreign-"));
  const target = path.join(directory, "s3.json");
  const foreign = { name: "foreign", credentials: [{ accessKey: "foreign", secretKey: "foreign" }], actions: ["Read:managed-bucket"] };
  const iam = new FileStorageIam(async () => target, async () => {}, () => testAdmin);
  try {
    await fs.writeFile(target, JSON.stringify({ identities: [adminIdentity, foreign] }));
    await iam.revoke(operation);
    assert.deepEqual(JSON.parse(await fs.readFile(target, "utf8")).identities, [adminIdentity, foreign]);
    await assert.rejects(iam.revoke({ ...operation, accessKeyId: testAdmin.accessKeyId }), /administrative/);
  } finally { await fs.rm(directory, { recursive: true, force: true }); }
});

test("bucket deletion consumes every page and rejects per-object errors", async () => {
  const calls: unknown[] = [];
  const engine = engineWith(async (command) => {
    calls.push(command);
    if (command instanceof ListObjectsV2Command) {
      return command.input.ContinuationToken
        ? { Contents: [{ Key: "second" }], IsTruncated: false }
        : { Contents: [{ Key: "first" }], IsTruncated: true, NextContinuationToken: "page-two" };
    }
    return {};
  });
  await engine.removeBucket(operation);
  assert.deepEqual(
    calls
      .filter((c): c is DeleteObjectsCommand => c instanceof DeleteObjectsCommand)
      .map((c) => c.input.Delete!.Objects),
    [[{ Key: "first" }], [{ Key: "second" }]],
  );
  assert.ok(calls.at(-1) instanceof DeleteBucketCommand);
  const partial = engineWith(async (command) => {
    if (command instanceof ListObjectsV2Command) return { Contents: [{ Key: "blocked" }] };
    if (command instanceof DeleteObjectsCommand) return { Errors: [{ Key: "blocked", Code: "AccessDenied" }] };
    assert.fail("Must not delete a bucket after a per-object failure");
  });
  await assert.rejects(partial.removeBucket(operation), /Some bucket objects/);
});

test("absence checks propagate permissions and transport failures", async () => {
  await assert.rejects(engineWith(async () => { throw errorNamed("AccessDenied"); }).exists(operation), /AccessDenied/);
  await assert.rejects(engineWith(async () => { throw new Error("connection reset"); }).exists(operation), /connection reset/);
  assert.equal(await engineWith(async () => { throw errorNamed("NoSuchBucket"); }).exists(operation), false);
});

test("revocation needs explicit unknown-key rejection, not a missing bucket or timeout", async () => {
  const revoked = engineWith(async () => { throw errorNamed("InvalidAccessKeyId"); });
  await revoked.revoke(operation);
  await assert.rejects(engineWith(async () => { throw errorNamed("NoSuchBucket"); }).revoke(operation), /revocation could not be confirmed/);
  await assert.rejects(engineWith(async () => { throw new Error("timeout"); }).revoke(operation), /revocation could not be confirmed/);
  await assert.rejects(engineWith(async () => { throw errorNamed("AccessDenied"); }).revoke(operation), /revocation could not be confirmed/);
});

test("activation is verified with the bucket credentials before publishing metadata", async () => {
  let attempts = 0;
  const active = engineWith(async (command) => {
    assert.ok(command instanceof ListObjectsV2Command);
    if (++attempts < 3) throw errorNamed("InvalidAccessKeyId");
    return {};
  });
  await active.grant(operation);
  assert.equal(attempts, 3);
  await assert.rejects(engineWith(async () => { throw errorNamed("AccessDenied"); }).grant(operation), /activation could not be confirmed/);
});


test("lost coordination stops IAM publication and bucket removal before their next effect", async () => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "factory-iam-lock-"));
  const target = path.join(directory, "s3.json");
  const config = JSON.stringify({ identities: [adminIdentity] });
  let checks = 0;
  const iam = new FileStorageIam(async () => target, async () => assert.fail("Must not reload after losing coordination"), () => testAdmin);
  try {
    await fs.writeFile(target, config);
    await assert.rejects(iam.grant(operation, async () => {
      if (++checks > 1) throw new Error("coordination lost");
    }), /coordination lost/);
    assert.equal(await fs.readFile(target, "utf8"), config);
    assert.deepEqual(await fs.readdir(directory), ["s3.json"]);
    const engine = engineWith(async (command) => {
      if (command instanceof ListObjectsV2Command) return { Contents: [{ Key: "protected" }] };
      assert.fail("Must not delete objects after losing coordination");
    });
    await assert.rejects(engine.removeBucket(operation, async () => { throw new Error("coordination lost"); }), /coordination lost/);
  } finally { await fs.rm(directory, { recursive: true, force: true }); }
});
