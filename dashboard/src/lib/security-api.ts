const API_URL = (process.env.MEDPROOF_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

export async function proxySecurityList(resource: 'alerts' | 'incidents') {
  const adminKey = process.env.MEDPROOF_SECURITY_ADMIN_KEY
  if (!adminKey) {
    return Response.json(
      { error: 'Set MEDPROOF_SECURITY_ADMIN_KEY in dashboard/.env to view security data.' },
      { status: 503 },
    )
  }

  try {
    const response = await fetch(`${API_URL}/security/${resource}`, {
      cache: 'no-store',
      headers: { 'X-Security-Admin-Key': adminKey },
      signal: AbortSignal.timeout(5000),
    })
    const body = await response.text()
    return new Response(body, {
      status: response.status,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
    })
  } catch {
    return Response.json(
      { error: 'Security data is unavailable from the middleware.' },
      { status: 503 },
    )
  }
}
