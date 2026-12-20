import test from "node:test";
import assert from "node:assert/strict";
import {
	DEFAULT_POSTGRES_PORT,
	DEFAULT_REGION,
	FALLBACK_POSTGRES_PORT,
	SEAWEEDFS_S3_PORT,
	isLocalOrPublicPostgresHost,
	resolveDefaultS3Endpoint,
	resolveDefaultS3Region,
	resolvePublicPostgresHost,
} from "../lib/runtime-constants";

test("Resource Plane runtime constants", async (t) => {
	await t.test("pin the shared defaults", () => {
		assert.strictEqual(DEFAULT_POSTGRES_PORT, 5432);
		assert.strictEqual(FALLBACK_POSTGRES_PORT, 54320);
		assert.strictEqual(SEAWEEDFS_S3_PORT, 8333);
		assert.strictEqual(DEFAULT_REGION, "us-east-1");
	});

	await t.test("public host resolution prefers PUBLIC_POSTGRES_HOST, then PUBLIC_HOST, then fallback", () => {
		assert.strictEqual(
			resolvePublicPostgresHost({
				PUBLIC_POSTGRES_HOST: "postgres.example.com",
				PUBLIC_HOST: "general.example.com",
			}),
			"postgres.example.com",
		);
		assert.strictEqual(
			resolvePublicPostgresHost({ PUBLIC_HOST: "general.example.com" }),
			"general.example.com",
		);
		assert.strictEqual(resolvePublicPostgresHost({}), "localhost");
		assert.strictEqual(resolvePublicPostgresHost({}, "db.internal"), "db.internal");
	});

	await t.test("default S3 endpoint uses the shared public host and explicit AWS endpoint", () => {
		assert.strictEqual(
			resolveDefaultS3Endpoint({
				AWS_ENDPOINT_URL_S3: "https://s3.example.com",
				PUBLIC_POSTGRES_HOST: "postgres.example.com",
			}),
			"https://s3.example.com",
		);
		assert.strictEqual(
			resolveDefaultS3Endpoint({
				PUBLIC_POSTGRES_HOST: "postgres.example.com",
				PUBLIC_HOST: "general.example.com",
			}),
			`http://postgres.example.com:${SEAWEEDFS_S3_PORT}`,
		);
		assert.strictEqual(
			resolveDefaultS3Endpoint({ PUBLIC_HOST: "general.example.com" }),
			`http://general.example.com:${SEAWEEDFS_S3_PORT}`,
		);
		assert.strictEqual(
			resolveDefaultS3Endpoint({}),
			`http://localhost:${SEAWEEDFS_S3_PORT}`,
		);
	});

	await t.test("default S3 region honors AWS_REGION then the shared default", () => {
		assert.strictEqual(resolveDefaultS3Region({ AWS_REGION: "eu-central-1" }), "eu-central-1");
		assert.strictEqual(resolveDefaultS3Region({}), DEFAULT_REGION);
	});

	await t.test("public host check recognizes loopback and both configured public hosts", () => {
		const env = { PUBLIC_POSTGRES_HOST: "postgres.example.com", PUBLIC_HOST: "general.example.com" };
		for (const host of ["localhost", "127.0.0.1", "postgres.example.com", "general.example.com"]) {
			assert.strictEqual(isLocalOrPublicPostgresHost(host, env), true, host);
		}
		assert.strictEqual(isLocalOrPublicPostgresHost("elsewhere.example.com", env), false);
	});

	await t.test("storage DEFAULT_S3_ENDPOINT resolves PUBLIC_HOST like Postgres credentials", async () => {
		const names = ["AWS_ENDPOINT_URL_S3", "PUBLIC_POSTGRES_HOST", "PUBLIC_HOST"] as const;
		const saved = new Map(names.map((name) => [name, process.env[name]]));
		try {
			delete process.env.AWS_ENDPOINT_URL_S3;
			delete process.env.PUBLIC_POSTGRES_HOST;
			process.env.PUBLIC_HOST = "general.example.com";
			const storage = await import("../services/storage");
			assert.strictEqual(
				storage.DEFAULT_S3_ENDPOINT,
				`http://general.example.com:${SEAWEEDFS_S3_PORT}`,
			);
		} finally {
			for (const name of names) {
				const value = saved.get(name);
				if (value === undefined) delete process.env[name];
				else process.env[name] = value;
			}
		}
	});
});
