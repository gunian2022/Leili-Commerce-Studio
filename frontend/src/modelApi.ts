import { call, json } from './api'

export type ProviderInfo = {
  id: string
  name: string
  kind: 'openai' | 'gemini'
  model: string
  base_url: string
}

type ProviderInput = Omit<ProviderInfo, 'id'> & { api_key: string }
const path = '/providers'
const providerPath = (id: string) => path + '/' + encodeURIComponent(id)

export async function listProviders(purpose?: 'image' | 'text') {
  const providers = await call<ProviderInfo[]>(path)
  if (!purpose) return providers
  // Only exclude known incompatible presets. Gateways use arbitrary model aliases.
  return providers.filter(({ model }) => {
    if (model === 'gemini-omni-1.2-flash') return false
    if (purpose === 'text' && ['gemini-3.1-flash-image', 'gpt-image-2'].includes(model)) return false
    return true
  })
}
export const createProvider = (data: ProviderInput) => call<ProviderInfo>(path, json(data))
export const testProvider = (id: string) =>
  call<{ ok: true }>(providerPath(id) + '/test', { method: 'POST' })
export const deleteProvider = (id: string) =>
  call<{ deleted: true }>(providerPath(id), { method: 'DELETE' })
