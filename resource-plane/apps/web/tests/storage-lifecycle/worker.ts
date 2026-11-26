import { StorageLifecycle } from "../../services/storage/_lifecycle";
import { PostgresStorageRepository } from "../../services/storage/_repository";
import { DiskEngine } from "./engine";

const [directory, projectId, bucketName, crashAt] = process.argv.slice(2);
const engine = new DiskEngine(directory);
if (crashAt === "grant") engine.grant = async () => process.exit(73);
const lifecycle = new StorageLifecycle(new PostgresStorageRepository(() => process.env.STORAGE_TEST_DATABASE_URL!), engine);
async function run() {
try {
  const storage = await lifecycle.create({ projectId, bucketName, endpoint: "http://storage-test:8333", region: "us-east-1" });
  process.stdout.write(JSON.stringify(storage));
} catch (error) {
  process.stderr.write((error as Error).message);
  process.exitCode = 1;
}

}
void run();
