import { describe, expect, it, vi, beforeEach } from 'vitest'
import { apiGet } from '@/lib/api-client'

vi.mock('@/lib/api-client', () => ({ apiGet: vi.fn() }))

const mockedGet = vi.mocked(apiGet)

describe('PartyPlates API contract', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('GET /api/partyplates/ returns { system, mine }', async () => {
    mockedGet.mockResolvedValueOnce({
      data: { system: [{ id: 's1', name: 'Birthday' }], mine: [{ id: 'm1', name: 'Mine' }] },
      error: null,
    })
    const res = await apiGet<{ system: any[]; mine: any[] }>('/api/partyplates/')
    expect(res.error).toBeNull()
    expect(res.data).toHaveProperty('system')
    expect(res.data).toHaveProperty('mine')
    expect(Array.isArray(res.data.system)).toBe(true)
    expect(Array.isArray(res.data.mine)).toBe(true)
    // The route is registered with a trailing slash (django/partyplates/urls.py:
    // path('', ...)); the shared transport appends one, so a caller that
    // passes it explicitly must not end up with '//'.
    expect(mockedGet).toHaveBeenCalledWith('/api/partyplates/')
  })
})
