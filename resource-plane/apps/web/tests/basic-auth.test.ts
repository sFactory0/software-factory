import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { NextRequest } from 'next/server'
import { middleware } from '../middleware'
import {
  extractBasicAuthCredentials,
  getOrCreateControlPlaneCredentials,
  ensureControlPlaneCredentialsInEnv,
  validateControlPlaneCredentials,
  createBasicAuthChallengeResponse,
  isExemptFromBasicAuth,
} from '../services/basic-auth'

test('Resources Dashboard Basic Authentication Seam (Strict WEB_UI_* only)', async (t) => {
  const originalUser = process.env.WEB_UI_USERNAME
  const originalPass = process.env.WEB_UI_PASSWORD
  const originalLegacyBasicUser = process.env.BASIC_AUTH_USERNAME
  const originalLegacyBasicPass = process.env.BASIC_AUTH_PASSWORD
  const originalLegacyCpUser = process.env.CONTROL_PLANE_USERNAME
  const originalLegacyCpPass = process.env.CONTROL_PLANE_PASSWORD
  const originalNodeEnv = process.env.NODE_ENV

  const clearEnv = () => {
    delete process.env.WEB_UI_USERNAME
    delete process.env.WEB_UI_PASSWORD
    delete process.env.BASIC_AUTH_USERNAME
    delete process.env.BASIC_AUTH_PASSWORD
    delete process.env.CONTROL_PLANE_USERNAME
    delete process.env.CONTROL_PLANE_PASSWORD
  }

  t.beforeEach(async () => {
    clearEnv()
  })

  t.after(async () => {
    clearEnv()
    if (originalUser !== undefined) process.env.WEB_UI_USERNAME = originalUser
    if (originalPass !== undefined) process.env.WEB_UI_PASSWORD = originalPass
    if (originalLegacyBasicUser !== undefined) process.env.BASIC_AUTH_USERNAME = originalLegacyBasicUser
    if (originalLegacyBasicPass !== undefined) process.env.BASIC_AUTH_PASSWORD = originalLegacyBasicPass
    if (originalLegacyCpUser !== undefined) process.env.CONTROL_PLANE_USERNAME = originalLegacyCpUser
    if (originalLegacyCpPass !== undefined) process.env.CONTROL_PLANE_PASSWORD = originalLegacyCpPass
    ;(process.env as any).NODE_ENV = originalNodeEnv
  })

  await t.test('extractBasicAuthCredentials extracts username and password from Authorization header', () => {
    const creds = extractBasicAuthCredentials('Basic ' + Buffer.from('admin:secret123').toString('base64'))
    assert.deepStrictEqual(creds, { username: 'admin', password: 'secret123' })

    const lowerCreds = extractBasicAuthCredentials('basic ' + Buffer.from('operator:pass!@#').toString('base64'))
    assert.deepStrictEqual(lowerCreds, { username: 'operator', password: 'pass!@#' })

    const colonsCreds = extractBasicAuthCredentials('Basic ' + Buffer.from('admin:pass:with:colons').toString('base64'))
    assert.deepStrictEqual(colonsCreds, { username: 'admin', password: 'pass:with:colons' })

    assert.strictEqual(extractBasicAuthCredentials(undefined), null)
    assert.strictEqual(extractBasicAuthCredentials(''), null)
    assert.strictEqual(extractBasicAuthCredentials('Bearer token123'), null)
    assert.strictEqual(extractBasicAuthCredentials('Basic notbase64:invalid!'), null)
    assert.strictEqual(extractBasicAuthCredentials('Basic ' + Buffer.from('nocolon').toString('base64')), null)
  })

  await t.test('getOrCreateControlPlaneCredentials strictly reads WEB_UI_* environment variables without legacy fallback', async () => {
    process.env.BASIC_AUTH_USERNAME = 'legacy-user'
    process.env.BASIC_AUTH_PASSWORD = 'legacy-password'
    process.env.CONTROL_PLANE_USERNAME = 'legacy-cp-user'
    process.env.CONTROL_PLANE_PASSWORD = 'legacy-cp-password'
    process.env.WEB_UI_USERNAME = 'custom-admin'
    process.env.WEB_UI_PASSWORD = 'custom-env-password'

    const creds = getOrCreateControlPlaneCredentials()
    assert.strictEqual(creds.username, 'custom-admin')
    assert.strictEqual(creds.password, 'custom-env-password')

    assert.strictEqual(
      validateControlPlaneCredentials({ username: 'custom-admin', password: 'custom-env-password' }),
      true,
    )
    assert.strictEqual(
      validateControlPlaneCredentials({ username: 'legacy-user', password: 'legacy-password' }),
      false,
    )
    assert.strictEqual(
      validateControlPlaneCredentials({ username: 'legacy-cp-user', password: 'legacy-cp-password' }),
      false,
    )
  })

  await t.test('ensureControlPlaneCredentialsInEnv writes WEB_UI_* credentials strictly to target env file if unset', async () => {
    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'resources-auth-test-'))
    const tempEnvFile = path.join(tempDir, '.env.local')
    fs.writeFileSync(tempEnvFile, '# Existing config\nFOO=bar\n', 'utf-8')

    try {
      const creds = ensureControlPlaneCredentialsInEnv(tempEnvFile)
      assert.strictEqual(creds.username, 'admin')
      assert.ok(creds.password)
      assert.ok(creds.password.length >= 16)

      const fileContent = fs.readFileSync(tempEnvFile, 'utf-8')
      assert.ok(fileContent.includes('FOO=bar'))
      assert.ok(fileContent.includes('WEB_UI_USERNAME="admin"'))
      assert.ok(fileContent.includes(`WEB_UI_PASSWORD="${creds.password}"`))

      assert.strictEqual(process.env.WEB_UI_USERNAME, 'admin')
      assert.strictEqual(process.env.WEB_UI_PASSWORD, creds.password)

      const creds2 = ensureControlPlaneCredentialsInEnv(tempEnvFile)
      assert.deepStrictEqual(creds2, creds)
    } finally {
      fs.rmSync(tempDir, { recursive: true, force: true })
    }
  })

  await t.test('validateControlPlaneCredentials rejects invalid or missing candidates', async () => {
    process.env.WEB_UI_USERNAME = 'admin'
    process.env.WEB_UI_PASSWORD = 'secret'
    assert.strictEqual(validateControlPlaneCredentials(null), false)
    assert.strictEqual(validateControlPlaneCredentials(undefined), false)
    assert.strictEqual(validateControlPlaneCredentials({ username: '', password: '' }), false)
    assert.strictEqual(validateControlPlaneCredentials({ username: 'admin', password: null }), false)
  })

  await t.test('createBasicAuthChallengeResponse returns 401 with Resources Dashboard realm', () => {
    const res = createBasicAuthChallengeResponse()
    assert.strictEqual(res.status, 401)
    assert.strictEqual(res.headers.get('WWW-Authenticate'), 'Basic realm="Resources Dashboard", charset="UTF-8"')
    assert.ok(res.headers.get('Content-Type')?.includes('text/plain'))
  })

  await t.test('isExemptFromBasicAuth correctly identifies exempted endpoints', () => {
    assert.strictEqual(isExemptFromBasicAuth('/mcp'), true)
    assert.strictEqual(isExemptFromBasicAuth('/mcp/'), true)
    assert.strictEqual(isExemptFromBasicAuth('http://localhost:3000/mcp'), true)
    assert.strictEqual(isExemptFromBasicAuth('/api/ca.crt'), true)
    assert.strictEqual(isExemptFromBasicAuth('/favicon.ico'), true)
    assert.strictEqual(isExemptFromBasicAuth('/'), false)
    assert.strictEqual(isExemptFromBasicAuth('/projects'), false)
  })

  await t.test('Next.js middleware enforces WEB_UI_* strictly with zero fallback and fails closed in production', async () => {
    ;(process.env as any).NODE_ENV = 'production'
    process.env.BASIC_AUTH_USERNAME = 'legacy-admin'
    process.env.BASIC_AUTH_PASSWORD = 'legacy-password'
    process.env.CONTROL_PLANE_USERNAME = 'legacy-cp'
    process.env.CONTROL_PLANE_PASSWORD = 'legacy-cp-password'

    // Missing WEB_UI_* in production fails closed with 500 even when legacy env vars exist
    const misconfigured = middleware(new NextRequest('http://localhost:3000/'))
    assert.strictEqual(misconfigured.status, 500)

    // Exempt routes still bypass Basic Auth in production
    assert.strictEqual(middleware(new NextRequest('http://localhost:3000/api/health')).status, 200)
    assert.strictEqual(middleware(new NextRequest('http://localhost:3000/api/ca.crt')).status, 200)
    assert.strictEqual(middleware(new NextRequest('http://localhost:3000/api/mcp')).status, 200)
    assert.strictEqual(middleware(new NextRequest('http://localhost:3000/mcp')).status, 200)

    process.env.WEB_UI_USERNAME = 'operator'
    process.env.WEB_UI_PASSWORD = 'shared-password'

    const unauth = middleware(new NextRequest('http://localhost:3000/'))
    assert.strictEqual(unauth.status, 401)
    assert.strictEqual(unauth.headers.get('WWW-Authenticate'), 'Basic realm="Resources Dashboard", charset="UTF-8"')

    const legacyAttempt = Buffer.from('legacy-admin:legacy-password').toString('base64')
    assert.strictEqual(
      middleware(
        new NextRequest('http://localhost:3000/projects', {
          headers: { Authorization: `Basic ${legacyAttempt}` },
        }),
      ).status,
      401,
    )

    const validAttempt = Buffer.from('operator:shared-password').toString('base64')
    assert.strictEqual(
      middleware(
        new NextRequest('http://localhost:3000/projects', {
          headers: { Authorization: `Basic ${validAttempt}` },
        }),
      ).status,
      200,
    )
  })
})
