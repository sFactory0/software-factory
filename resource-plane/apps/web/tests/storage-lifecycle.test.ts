import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { storageTestDatabase } from "./storage-lifecycle/database";
import { StorageLifecycle } from "../services/storage/_lifecycle";
import { PostgresStorageRepository } from "../services/storage/_repository";
import type { StorageRepository, StorageSession } from "../services/storage/_types";
import { DiskEngine, testAdmin } from "./storage-lifecycle/engine";

const databaseUrl = process.env.STORAGE_TEST_DATABASE_URL;
const endpoint = "http://storage-test:8333";
const region = "us-east-1";

// The URL must point at a disposable database. This suite creates an isolated schema and
// refuses to use the app's DATABASE_URL, so running ordinary tests cannot truncate live data.
test("durable storage lifecycle through the production PostgreSQL seam", { skip: !databaseUrl }, async (t) => {
  const database = await storageTestDatabase(databaseUrl!);
  const { client, url: isolatedUrl } = database;
  const repository = new PostgresStorageRepository(() => isolatedUrl);
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), "factory-storage-"));
  const configPath = path.join(directory, "s3.json");
  const initialConfig = { identities: [
    { name: "admin", actions: ["Admin"], credentials: [{ accessKey: testAdmin.accessKeyId, secretKey: testAdmin.secretAccessKey }] },
    { name: "external", actions: ["Read:shared"], credentials: [{ accessKey: "external", secretKey: "external-secret" }] },
  ] };
  const engine = new DiskEngine(directory);
  let projectId = "";
  const create = (name: string, repo: StorageRepository = repository, external = engine) =>
    new StorageLifecycle(repo, external).create({ projectId, bucketName: name, endpoint, region });
  const queryCount = async (table: string) => Number((await client.query(`SELECT count(*) FROM ${table}`)).rows[0].count);
  const injected = (method: keyof StorageSession): StorageRepository => ({
    ...repository, getRecord: repository.getRecord.bind(repository), getOperation: repository.getOperation.bind(repository), list: repository.list.bind(repository),
    exclusive: (run) => repository.exclusive((session) => run(new Proxy(session, {
      get(target, key) {
        if (key === method) return async () => { throw new Error("injected metadata failure"); };
        const member = Reflect.get(target, key);
        return typeof member === "function" ? member.bind(target) : member;
      },
    }))),
  });
  const worker = (name: string, crashAt = "") => new Promise<{ code: number | null; out: string; error: string }>((resolve, reject) => {
    const child = spawn(process.execPath, ["--import", "tsx", "tests/storage-lifecycle/worker.ts", directory, projectId, name, crashAt], {
      env: { ...process.env, STORAGE_TEST_DATABASE_URL: isolatedUrl }, stdio: ["ignore", "pipe", "pipe"],
    });
    let out = "", error = "";
    child.stdout.on("data", (chunk) => { out += chunk; });
    child.stderr.on("data", (chunk) => { error += chunk; });
    child.on("error", reject);
    child.on("exit", (code) => resolve({ code, out, error }));
  });
  t.beforeEach(async () => {
    await client.query("TRUNCATE storage_operations, object_storages, projects CASCADE");
    projectId = (await client.query("INSERT INTO projects (name, slug) VALUES ('Storage Test', gen_random_uuid()::text) RETURNING id")).rows[0].id;
    for (const name of await fs.readdir(directory)) await fs.rm(path.join(directory, name), { force: true });
    await fs.writeFile(configPath, JSON.stringify(initialConfig));
  });
  t.after(async () => {
    await database.cleanup();
    await fs.rm(directory, { recursive: true, force: true });
  });

  await t.test("metadata failure hides creation; retry reuses the durable key and publishes once", async () => {
    await assert.rejects(create("metadata-failure", injected("completeCreate")), /metadata failure/);
    const pending = await repository.getOperation("metadata-failure");
    assert.ok(pending);
    assert.equal(pending.stage, "bucket_created");
    assert.deepEqual(await repository.list(projectId), []);
    assert.equal(await new StorageLifecycle(repository, engine).usable(pending.id), null);
    const ready = await create("metadata-failure");
    assert.equal(ready.accessKeyId, pending.accessKeyId);
    assert.equal(ready.secretAccessKey, pending.secretAccessKey);
    assert.equal(ready.id, pending.id);
    assert.equal(await queryCount("object_storages"), 1);
    assert.equal(await queryCount("storage_operations"), 0);
    assert.equal("ownershipToken" in ready, false);
  });

  await t.test("a failed post-effect checkpoint retains its earlier stage and recovers from the ownership tag", async () => {
    const checkpointFailure: StorageRepository = {
      getRecord: repository.getRecord.bind(repository), getOperation: repository.getOperation.bind(repository), list: repository.list.bind(repository),
      exclusive: (run) => repository.exclusive((session) => run(new Proxy(session, {
        get(target, key) {
          if (key === "saveOperation") return async (operation: Parameters<StorageSession["saveOperation"]>[0]) => {
            if (operation.stage === "bucket_created") throw new Error("checkpoint failed");
            return target.saveOperation(operation);
          };
          const member = Reflect.get(target, key);
          return typeof member === "function" ? member.bind(target) : member;
        },
      }))),
    };
    await assert.rejects(create("checkpoint-failure", checkpointFailure), /checkpoint failed/);
    assert.equal((await repository.getOperation("checkpoint-failure"))?.stage, "creating_bucket");
    const ready = await create("checkpoint-failure");
    assert.equal(await queryCount("object_storages"), 1);
    assert.equal(ready.bucketName, "checkpoint-failure");
  });

  await t.test("a terminated worker resumes through a fresh process and preserves credentials", async () => {
    const crashed = await worker("process-restart", "grant");
    assert.equal(crashed.code, 73, crashed.error);
    const operation = await repository.getOperation("process-restart");
    assert.ok(operation);
    const recovered = await worker("process-restart");
    assert.equal(recovered.code, 0, recovered.error);
    assert.equal(JSON.parse(recovered.out).accessKeyId, operation.accessKeyId);
    assert.equal(await queryCount("storage_operations"), 0);
  });

  await t.test("independent writers preserve every IAM identity, and one bucket cannot publish twice", async () => {
    const results = await Promise.all(["worker-one", "worker-two", "worker-three"].map((name) => worker(name)));
    for (const result of results) assert.equal(result.code, 0, result.error);
    const config = JSON.parse(await fs.readFile(configPath, "utf8"));
    assert.equal(config.identities.length, 5);
    assert.deepEqual(config.identities.slice(0, 2), initialConfig.identities);
    const competing = await Promise.all([worker("same-bucket"), worker("same-bucket")]);
    assert.deepEqual(competing.map((result) => result.code).sort(), [0, 1]);
    assert.match(competing.find((result) => result.code !== 0)!.error, /already exists/);
  });

  await t.test("unknown existing buckets and ambiguous creates require repair without adoption", async () => {
    await fs.writeFile(path.join(directory, "unmanaged.bucket"), "external-owner");
    await assert.rejects(create("unmanaged"), /already exists/);
    assert.equal(await fs.readFile(path.join(directory, "unmanaged.bucket"), "utf8"), "external-owner");
    const uncertain = new DiskEngine(directory);
    uncertain.create = async (storage) => {
      await fs.writeFile(path.join(directory, `${storage.bucketName}.bucket`), "");
      throw new Error("lost create response");
    };
    await assert.rejects(create("uncertain", repository, uncertain), /lost create response/);
    await assert.rejects(create("uncertain"), /Operator repair required/);
    assert.equal(await queryCount("object_storages"), 0);
    assert.deepEqual(JSON.parse(await fs.readFile(configPath, "utf8")), initialConfig);
  });

  await t.test("pending creates cannot be claimed with a different project or endpoint", async () => {
    await assert.rejects(create("reserved-bucket", injected("completeCreate")));
    const lifecycle = new StorageLifecycle(repository, engine);
    await assert.rejects(lifecycle.create({ projectId, bucketName: "reserved-bucket", endpoint: "http://other:8333", region }), /reserved by another/);
    const otherProject = (await client.query("INSERT INTO projects (name, slug) VALUES ('Storage Test', gen_random_uuid()::text) RETURNING id")).rows[0].id;
    await assert.rejects(lifecycle.create({ projectId: otherProject, bucketName: "reserved-bucket", endpoint, region }), /reserved by another/);
  });

  await t.test("failed deletion remains visible without credentials and recovers on retry", async () => {
    const ready = await create("delete-failure");
    const failing = new DiskEngine(directory);
    failing.removeBucket = async () => { throw new Error("object deletion failed"); };
    await assert.rejects(new StorageLifecycle(repository, failing).delete(ready.id), /object deletion failed/);
    const [visible] = await repository.list(projectId);
    assert.equal(visible.lifecycleStatus, "deleting");
    assert.equal(visible.accessKeyId, "");
    assert.equal(visible.secretAccessKey, "");
    await assert.rejects(new StorageLifecycle(repository, engine).usable(ready.id), /deletion is incomplete/);
    assert.equal(await new StorageLifecycle(repository, engine).delete(ready.id), true);
    assert.equal(await queryCount("object_storages"), 0);
    assert.equal(await queryCount("storage_operations"), 0);
    assert.equal(await engine.exists({ ...ready, ownershipToken: ready.id }), false);
  });

  await t.test("revocation failure retains progress; metadata failure after revocation is also retryable", async () => {
    const ready = await create("revoke-failure");
    const failing = new DiskEngine(directory);
    failing.revoke = async () => { throw new Error("reload failed"); };
    await assert.rejects(new StorageLifecycle(repository, failing).delete(ready.id), /reload failed/);
    assert.equal((await repository.getOperation(ready.id))?.stage, "bucket_removed");
    await assert.rejects(new StorageLifecycle(injected("completeDelete"), engine).delete(ready.id), /metadata failure/);
    assert.equal(await queryCount("object_storages"), 1);
    assert.equal(await new StorageLifecycle(repository, engine).delete(ready.id), true);
    assert.deepEqual(JSON.parse(await fs.readFile(configPath, "utf8")), initialConfig);
  });

  await t.test("retry never removes a replacement bucket after its original was deleted", async () => {
    const ready = await create("replacement");
    const failing = new DiskEngine(directory);
    failing.revoke = async () => { throw new Error("reload failed"); };
    await assert.rejects(new StorageLifecycle(repository, failing).delete(ready.id));
    await fs.writeFile(path.join(directory, "replacement.bucket"), "new-owner");
    await assert.rejects(new StorageLifecycle(repository, engine).delete(ready.id), /Operator repair required/);
    assert.equal(await fs.readFile(path.join(directory, "replacement.bucket"), "utf8"), "new-owner");
  });
});
