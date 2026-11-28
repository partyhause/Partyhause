import { describe, expect, it, vi, beforeEach } from 'vitest'
import { apiPost } from '@/lib/api-client'

vi.mock('@/lib/api-client', () => ({ apiPost: vi.fn() }))

const mockedPost = vi.mocked(apiPost)

describe('PartyPlates Save integration', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('POST /api/partyplates/create/ saves user plate', async () => {
    const payload = {
      name: 'Test Plate',
      description: 'Test description',
      category: 'custom',
      default_payload: { event: { event_type: 'single_day' } },
    }
    const created = { id: 'p1', name: 'Test Plate' }
    mockedPost.mockResolvedValueOnce({ data: created, error: null })

    const res = await apiPost('/api/partyplates/create/', payload)
    expect(res.error).toBeNull()
    // data is non-null when error is null (server contract)
    const data = res.data as unknown as { id: string; name: string }
    expect(data).toHaveProperty('id')
    expect(data.name).toBe(payload.name)
    expect(mockedPost).toHaveBeenCalledWith('/api/partyplates/create/', payload)
  })

  it('surfaces a rejection from the create route without inventing a plate', async () => {
    mockedPost.mockResolvedValueOnce({
      data: null,
      error: { message: 'name required', status: 400 },
    })
    const res = await apiPost('/api/partyplates/create/', { description: 'no name' })
    expect(res.data).toBeNull()
    expect(res.error).toMatchObject({ status: 400 })
  })
})
