import { describe, expect, it } from 'vitest'
import { ApiError } from '@/api/http'
import { useServerFieldErrors } from './useServerFieldErrors'

describe('useServerFieldErrors', () => {
  it('maps ApiError.fieldErrors onto the reactive map', () => {
    const { fieldErrors, applyServerErrors } = useServerFieldErrors()
    const err = new ApiError('validation failed', {
      status: 422,
      fieldErrors: { formId: 'Input should be a valid integer', data: 'Field required' },
    })
    expect(applyServerErrors(err)).toBe(true)
    expect(fieldErrors).toEqual({
      formId: 'Input should be a valid integer',
      data: 'Field required',
    })
  })

  it('returns false and leaves the map empty for non-field errors', () => {
    const { fieldErrors, applyServerErrors } = useServerFieldErrors()
    expect(applyServerErrors(new ApiError('forbidden', { status: 403 }))).toBe(false)
    expect(applyServerErrors(new Error('boom'))).toBe(false)
    expect(applyServerErrors(undefined)).toBe(false)
    expect(Object.keys(fieldErrors)).toHaveLength(0)
  })

  it('clears stale errors before applying new ones', () => {
    const { fieldErrors, applyServerErrors, clearServerErrors } = useServerFieldErrors()
    applyServerErrors(new ApiError('x', { status: 422, fieldErrors: { a: '1' } }))
    applyServerErrors(new ApiError('y', { status: 422, fieldErrors: { b: '2' } }))
    expect(fieldErrors).toEqual({ b: '2' })

    clearServerErrors()
    expect(Object.keys(fieldErrors)).toHaveLength(0)
  })
})
