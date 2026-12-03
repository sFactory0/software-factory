import { databaseCheck } from "@repo/db";
import { storageCheck } from "@repo/storage";
import { createHealthHandler } from "@repo/web";
import { db } from "../../../db";
import { storage } from "../../../lib/storage";

export const dynamic = "force-dynamic";

export const GET = createHealthHandler({
  database: databaseCheck(db),
  storage: storageCheck(storage),
});
