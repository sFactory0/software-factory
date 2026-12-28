import test from 'node:test'
import assert from 'node:assert/strict'
import { GET } from '../app/api/health/route'
import {
  ensureSystemReady,
  resolvePostgresPort,
  resolveSeaweedFSPort,
} from '../services/bootstrap'

test('Live Service Health Status Seam', async (t) => {
  await t.test('GET /api/health returns valid services health structure', async () => {
    await ensureSystemReady()
    const response = await GET()
    assert.strictEqual(response.status, 200)
    const health = await response.json()
    assert.ok(health)
    assert.strictEqual(health.postgres.name, 'PostgreSQL')
    assert.strictEqual(health.seaweedfs.name, 'SeaweedFS')
    assert.strictEqual(health.postgres.status, 'healthy')
    assert.strictEqual(health.seaweedfs.status, 'healthy')
    assert.strictEqual(health.postgres.port, await resolvePostgresPort())
    assert.strictEqual(health.seaweedfs.port, await resolveSeaweedFSPort())
  })
})
