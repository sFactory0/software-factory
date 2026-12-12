import test from 'node:test'
import assert from 'node:assert/strict'
import crypto from 'node:crypto'
import { getCaCertificate, ensureTlsCertificates } from '../services/bootstrap'

test('Public Root CA Certificate HTTP Route Seam (/api/ca.crt)', async (t) => {
  // Ensure certificates exist before running route tests
  await ensureTlsCertificates()

  await t.test('GET /api/ca.crt serves raw PEM Root CA certificate with proper headers', async () => {
    const routeModule = await import('../app/api/ca.crt/route.js')
    assert.strictEqual(typeof routeModule.GET, 'function', 'Route must export a GET handler')

    const response = await routeModule.GET()
    assert.strictEqual(response.status, 200)

    // Verify headers
    const contentType = response.headers.get('content-type')
    assert.strictEqual(contentType, 'application/x-x509-ca-cert')

    const contentDisposition = response.headers.get('content-disposition')
    assert.strictEqual(contentDisposition, 'inline; filename="ca.crt"')

    // Verify body content
    const pem = await response.text()
    assert.ok(pem.includes('-----BEGIN CERTIFICATE-----'))
    assert.ok(pem.includes('-----END CERTIFICATE-----'))

    // Verify it matches getCaCertificate()
    const expectedCa = getCaCertificate()
    assert.strictEqual(pem.trim(), expectedCa.trim())

    // Verify certificate validity
    const x509 = new crypto.X509Certificate(pem)
    assert.strictEqual(x509.subject, 'CN=Neon Local Root CA')
  })
})
