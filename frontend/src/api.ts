import type { CandidateRow, DashboardPayload, PageResult, RecommendationRow } from './types'

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      ...options,
      headers: {
        Accept: 'application/json',
        ...(options.body instanceof Blob ? { 'Content-Type': 'text/csv' } : {}),
        ...(options.headers || {}),
      },
    })
  } catch {
    throw new Error('Cannot reach the local dashboard API. Check that the dashboard server is running.')
  }
  if (!response.ok) {
    const body = await response.text()
    let message = body
    try {
      const parsed = JSON.parse(body) as { detail?: string }
      message = parsed.detail || body
    } catch {
      // Keep the plain-text server response.
    }
    throw new Error(`Request failed (${response.status}): ${message}`)
  }
  return response.json() as Promise<T>
}

export const api = {
  dashboard: () => request<DashboardPayload>('/api/dashboard'),
  browseCampaignFolder: (initialDir = '') => request<{ path: string; cancelled: boolean }>(`/api/campaign/browse?initial_dir=${encodeURIComponent(initialDir)}`),
  setCampaignPath: (path: string) => request<{ message: string; campaign_path: string; workspace: string; campaign_id?: string; total_candidates: number; parameter_columns: string[] }>('/api/campaign', {
    method: 'POST',
    body: JSON.stringify({ path }),
    headers: { 'Content-Type': 'application/json' },
  }),
  candidates: (offset = 0, limit = 25, state = 'ALL') =>
    request<PageResult<CandidateRow>>(`/api/candidates?offset=${offset}&limit=${limit}&state=${encodeURIComponent(state)}`),
  recommendations: (offset = 0, limit = 25) =>
    request<PageResult<RecommendationRow>>(`/api/recommendations?offset=${offset}&limit=${limit}`),
  control: (command: 'START' | 'PAUSE' | 'RESUME' | 'STOP') =>
    request<{ message: string; pid: number | null; worker_alive: boolean }>(`/api/worker/${command}`, { method: 'POST' }),
  logs: (kind = 'worker', limit = 250) =>
    request<{ kind: string; lines: string[] }>(`/api/logs?kind=${kind}&limit=${limit}`),
}
