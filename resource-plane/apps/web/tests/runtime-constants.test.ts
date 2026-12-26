import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
	DEFAULT_POSTGRES_PORT,
	DEFAULT_REGION,
	FALLBACK_POSTGRES_PORT,
	SEAWEEDFS_S3_PORT,
	SYSTEM_DATABASE_NAME,
	isLocalOrPublicPostgresHost,
	resolveDefaultS3Endpoint,
	resolveDefaultS3Region,
	resolvePublicPostgresHost,
	resolveSeaweedFSPort,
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

	await t.test("SeaweedFS S3 host port honors SEAWEEDFS_S3_PORT then the shared default", () => {
		assert.strictEqual(resolveSeaweedFSPort({}), SEAWEEDFS_S3_PORT);
		assert.strictEqual(resolveSeaweedFSPort({ SEAWEEDFS_S3_PORT: "41234" }), 41234);
		assert.strictEqual(resolveSeaweedFSPort({ SEAWEEDFS_S3_PORT: "0" }), SEAWEEDFS_S3_PORT);
		assert.strictEqual(resolveSeaweedFSPort({ SEAWEEDFS_S3_PORT: "not-a-port" }), SEAWEEDFS_S3_PORT);
		assert.strictEqual(
			resolveDefaultS3Endpoint({
				PUBLIC_HOST: "general.example.com",
				SEAWEEDFS_S3_PORT: "41234",
			}),
			"http://general.example.com:41234",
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
		const names = ["AWS_ENDPOINT_URL_S3", "PUBLIC_POSTGRES_HOST", "PUBLIC_HOST", "SEAWEEDFS_S3_PORT"] as const;
		const saved = new Map(names.map((name) => [name, process.env[name]]));
		try {
			delete process.env.AWS_ENDPOINT_URL_S3;
			delete process.env.PUBLIC_POSTGRES_HOST;
			delete process.env.SEAWEEDFS_S3_PORT;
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

	await t.test("project detail page resolves the configured S3 endpoint server-side and client displays it", () => {
		const page = fs.readFileSync(
			path.resolve(process.cwd(), "app/projects/[projectId]/page.tsx"),
			"utf8",
		);
		const client = fs.readFileSync(
			path.resolve(process.cwd(), "app/projects/[projectId]/project-detail-client.tsx"),
			"utf8",
		);
		assert.match(
			page,
			/import\s*\{\s*resolveDefaultS3Endpoint\s*\}\s*from\s*"@\/lib\/runtime-constants"/,
		);
		assert.match(page, /const s3Endpoint = resolveDefaultS3Endpoint\(process\.env\);/);
		assert.match(page, /<ProjectDetailPage[\s\S]*s3Endpoint=\{s3Endpoint\}/);
		assert.match(client, /s3Endpoint:\s*string;/);
		assert.match(client, /Endpoint\s*<\/label>[\s\S]{0,400}\{s3Endpoint\}/);
		assert.ok(!client.includes("http://localhost:8333"));
		assert.ok(!client.includes("services/bootstrap"));
	});

	await t.test("drizzle config fallback uses SYSTEM_DATABASE_NAME instead of template_db", async () => {
		const previous = process.env.DATABASE_URL;
		delete process.env.DATABASE_URL;
		try {
			const config = (await import("../drizzle.config")).default as {
				dbCredentials: { url: string };
			};
			assert.strictEqual(
				config.dbCredentials.url,
				`postgres://postgres:postgres@localhost:${DEFAULT_POSTGRES_PORT}/${SYSTEM_DATABASE_NAME}`,
			);
			assert.ok(!config.dbCredentials.url.includes("template_db"));
		} finally {
			if (previous === undefined) delete process.env.DATABASE_URL;
			else process.env.DATABASE_URL = previous;
		}
	});
});
