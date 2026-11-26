import fs from "node:fs/promises";
import path from "node:path";
import crypto from "node:crypto";
import pg from "pg";

export async function storageTestDatabase(databaseUrl: string) {
  const client = new pg.Client({ connectionString: databaseUrl });
  await client.connect();
  const schema = `storage_test_${crypto.randomBytes(8).toString("hex")}`;
  await client.query(`CREATE SCHEMA ${schema}`);
  try {
    await client.query(`SET search_path TO ${schema}`);
    for (const migration of ["0000_natural_mother_askani", "0001_wide_venus", "0002_storage_lifecycle"]) {
      const sql = await fs.readFile(path.resolve(`drizzle/${migration}.sql`), "utf8");
      await client.query(sql.replaceAll('REFERENCES "public".', `REFERENCES "${schema}".`));
    }
    const url = new URL(databaseUrl);
    url.searchParams.set("options", `-csearch_path=${schema}`);
    return { client, url: url.toString(), cleanup: async () => {
      try { await client.query(`DROP SCHEMA ${schema} CASCADE`); } finally { await client.end(); }
    } };
  } catch (error) {
    await client.query(`DROP SCHEMA ${schema} CASCADE`).catch(() => {});
    await client.end();
    throw error;
  }
}
