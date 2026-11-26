import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { S3Client, PutObjectCommand, ListObjectsV2Command, GetBucketTaggingCommand } from "@aws-sdk/client-s3";
import { StorageLifecycle } from "../services/storage/_lifecycle";
import { PostgresStorageRepository } from "../services/storage/_repository";
import { SeaweedStorageEngine, OWNERSHIP_TAG } from "../services/storage/_engine";
import type { StorageRepository } from "../services/storage/_types";
import { FileStorageIam } from "../services/storage/_iam";
import { killContainer } from "../services/docker";
import { storageTestDatabase } from "./storage-lifecycle/database";
import { testAdmin } from "./storage-lifecycle/engine";

const url = process.env.STORAGE_TEST_DATABASE_URL;
const endpoint = process.env.STORAGE_TEST_S3_ENDPOINT;
const config = process.env.STORAGE_TEST_S3_CONFIG;
const container = process.env.STORAGE_TEST_S3_CONTAINER;

test("real SeaweedFS ownership, credential activation, metadata recovery and revocation", {
  skip: !url || !endpoint || !config || !container,
}, async () => {
  const database = await storageTestDatabase(url!);
  const repository = new PostgresStorageRepository(() => database.url);
  const iam = new FileStorageIam(async () => config!, () => killContainer(container!, "SIGHUP"), () => testAdmin);
  const clients: S3Client[] = [];
  const clientFor = (storage: { endpoint: string; region: string }, credentials = testAdmin) => {
    const client = new S3Client({ endpoint: storage.endpoint, region: storage.region, credentials, forcePathStyle: true, maxAttempts: 1 });
    clients.push(client);
    return client;
  };
  const engine = new SeaweedStorageEngine(iam, clientFor);
  const lifecycle = new StorageLifecycle(repository, engine);
  const ids: string[] = [];
  try {
    const projectId = (await database.client.query("INSERT INTO projects (name,slug) VALUES ('Live Test',gen_random_uuid()::text) RETURNING id")).rows[0].id;
    const bucketName = `factory-live-${Date.now()}`;
    const failingRepository: StorageRepository = {
      getRecord: repository.getRecord.bind(repository), getOperation: repository.getOperation.bind(repository), list: repository.list.bind(repository),
      exclusive: (run) => repository.exclusive((session) => run(new Proxy(session, {
        get(target, key) {
          if (key === "completeCreate") return async () => { throw new Error("lost metadata write"); };
          const member = Reflect.get(target, key);
          return typeof member === "function" ? member.bind(target) : member;
        },
      }))),
    };
    const input = { projectId, bucketName, endpoint: endpoint!, region: "us-east-1" };
    await assert.rejects(new StorageLifecycle(failingRepository, engine).create(input), /lost metadata write/);
    const pending = await repository.getOperation(bucketName);
    assert.ok(pending);
    assert.deepEqual(await lifecycle.list(projectId), []);
    const storage = await lifecycle.create(input);
    assert.equal(storage.accessKeyId, pending.accessKeyId);
    assert.equal(storage.secretAccessKey, pending.secretAccessKey);
    ids.push(storage.id);
    const own = clientFor(storage, storage);
    await own.send(new PutObjectCommand({ Bucket: bucketName, Key: "owned.txt", Body: "recovery test" }));
    assert.equal((await own.send(new ListObjectsV2Command({ Bucket: bucketName }))).Contents?.[0]?.Key, "owned.txt");
    const admin = clientFor(storage);
    const tags = await admin.send(new GetBucketTaggingCommand({ Bucket: bucketName }));
    assert.ok(tags.TagSet?.some((tag) => tag.Key === OWNERSHIP_TAG && tag.Value === storage.id));
    assert.equal(await lifecycle.delete(storage.id), true);
    ids.splice(ids.indexOf(storage.id), 1);
    await assert.rejects(own.send(new ListObjectsV2Command({ Bucket: bucketName })),
      (error: Error) => ["InvalidAccessKeyId", "InvalidAccessKeyID"].includes(error.name));
    assert.equal(await lifecycle.usable(storage.id), null);
    const published = JSON.parse(await fs.readFile(config!, "utf8"));
    assert.ok(!published.identities.some((identity: { credentials: { accessKey: string }[] }) =>
      identity.credentials.some((key) => key.accessKey === storage.accessKeyId)));
  } finally {
    for (const id of ids) await lifecycle.delete(id).catch(() => {});
    for (const client of clients) client.destroy();
    await database.cleanup();
  }
});
