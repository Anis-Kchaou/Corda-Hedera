import { proxySecurityList } from '@/lib/security-api'

export async function GET() {
  return proxySecurityList('incidents')
}
