import type { KnowledgeBrowseDocument, KnowledgeBrowseFolder } from '@/api/types'

/** 导航历史栈里的一个位置（空间 / 文件夹 / 分类，或三者全空 = 全部文件） */
export interface DriveLocation {
  spaceId: number | null
  folderId: number | null
  categoryId: number | null
}

/** 列表行模型：子文件夹与文档混排成同一张表（子文件夹在前） */
export interface DriveRow extends Record<string, unknown> {
  id: string
  kind: 'folder' | 'document'
  name: string
  ext: string
  updateTime: string
  updater: string
  size: number
  docCount: number
  externalAccess: boolean
  restricted: boolean
  folder: KnowledgeBrowseFolder | null
  document: KnowledgeBrowseDocument | null
}

/** 下拉选项（空间 / 分类） */
export interface DriveOption {
  label: string
  value: number
}
