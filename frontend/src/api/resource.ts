import { request, toQuery } from './http'
import type {
  ResourceCategoryRow,
  ResourceEventRow,
  ResourceInstrumentRow,
  ResourceRow,
} from './types'

export interface ResourcePage {
  items: ResourceRow[]
  total: number
  page: number
  size: number
}

export function listResources(params: Record<string, unknown> = {}): Promise<ResourcePage> {
  return request({ url: '/asset/resources', method: 'get', params: toQuery(params) })
}

export function getResourceCounts(): Promise<{
  all: number
  byObjectType: Record<string, number>
  byStatus: Record<string, number>
}> {
  return request({ url: '/asset/resources/counts', method: 'get' })
}

export function getResource(id: number): Promise<ResourceRow & {
  instrumentItems: ResourceInstrumentRow[]
  eventItems: ResourceEventRow[]
}> {
  return request({ url: `/asset/resources/${id}`, method: 'get' })
}

export function updateResource(id: number, payload: Record<string, unknown>): Promise<ResourceRow> {
  return request({ url: `/asset/resources/${id}`, method: 'put', data: payload })
}

export function generateResourceCode(id: number, rebuild = false): Promise<ResourceRow> {
  return request({ url: `/asset/resources/${id}/code`, method: 'post', data: { rebuild } })
}

export function syncResources(): Promise<Record<string, number>> {
  return request({ url: '/asset/resources/sync', method: 'post' })
}

export function backfillResourceCodes(): Promise<{ scanned: number; created: number }> {
  return request({ url: '/asset/resources/backfill-codes', method: 'post' })
}

export function resolveResourceAlias(q: string): Promise<{
  aliasCode: string
  resourceId: number | null
  resourceCode: string
  objectType: string
  source: string
} | null> {
  return request({ url: '/asset/resources/aliases', method: 'get', params: { q } })
}

export function listResourceCategories(q = '', limit = 100): Promise<{ items: ResourceCategoryRow[] }> {
  return request({ url: '/asset/resource-categories', method: 'get', params: { q, limit } })
}

