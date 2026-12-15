<script setup lang="ts">
/**
 * 模型中心·全景对照（0.51.0）。
 *
 * 把用户在旧系统里看到的结构**逐条列出**，标明在本系统的落位与跳转链接：
 * 「整合到别处 / 共用底座」的不再是「找不到」，而是「在这里，点一下就到」。
 *
 * 数据在 `../data/mcAtlas.json`（纯数据文件，随菜单改版同步维护）。
 */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import atlas from '../data/mcAtlas.json'

defineOptions({ name: 'McAtlas' })

interface AtlasItem {
  name: string
  where: string
  path: string
  state: 'ok' | 'moved' | 'partial' | 'gap'
}
interface AtlasGroup {
  title: string
  items: AtlasItem[]
}

const NS = 'project.center'
const { t } = useI18n()
const router = useRouter()

const groups = atlas.groups as AtlasGroup[]
const keyword = ref('')

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return groups
  return groups
    .map((g) => ({
      ...g,
      items: g.items.filter(
        (i) => i.name.toLowerCase().includes(kw) || i.where.toLowerCase().includes(kw) || g.title.toLowerCase().includes(kw),
      ),
    }))
    .filter((g) => g.items.length > 0)
})

const stats = computed(() => {
  const all = groups.flatMap((g) => g.items)
  return {
    total: all.length,
    ok: all.filter((i) => i.state === 'ok').length,
    moved: all.filter((i) => i.state === 'moved').length,
    partial: all.filter((i) => i.state === 'partial').length,
    gap: all.filter((i) => i.state === 'gap').length,
  }
})

function stateType(state: AtlasItem['state']): 'success' | 'warning' | 'info' | 'danger' {
  if (state === 'ok') return 'success'
  if (state === 'moved') return 'info'
  if (state === 'partial') return 'warning'
  return 'danger'
}

function go(path: string) {
  if (path) void router.push(path)
}
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <div class="atlas-head">
      <h2 class="atlas-title">{{ t(`${NS}.atlasTitle`) }}</h2>
      <el-input v-model="keyword" clearable class="atlas-search" :placeholder="t(`${NS}.atlasSearch`)" />
    </div>

    <div class="atlas-stats">
      <el-tag type="success">{{ t(`${NS}.state.ok`) }} {{ stats.ok }}</el-tag>
      <el-tag type="info">{{ t(`${NS}.state.moved`) }} {{ stats.moved }}</el-tag>
      <el-tag type="warning">{{ t(`${NS}.state.partial`) }} {{ stats.partial }}</el-tag>
      <el-tag type="danger">{{ t(`${NS}.state.gap`) }} {{ stats.gap }}</el-tag>
      <span class="atlas-total">{{ t(`${NS}.atlasTotal`, { count: stats.total }) }}</span>
    </div>

    <section v-for="group in filtered" :key="group.title" class="bs-page-card atlas-group">
      <h4 class="atlas-group-title">{{ group.title }}</h4>
      <el-table :data="group.items" size="small" border>
        <el-table-column prop="name" :label="t(`${NS}.col.structure`)" min-width="200" show-overflow-tooltip />
        <el-table-column prop="where" :label="t(`${NS}.col.where`)" min-width="320" show-overflow-tooltip />
        <el-table-column :label="t(`${NS}.col.state`)" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="stateType(row.state)">{{ t(`${NS}.state.${row.state}`) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.action.operate')" width="100" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.path" link type="primary" @click="go(row.path)">{{ t('common.action.view') }}</el-button>
            <span v-else>-</span>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-empty v-if="!filtered.length" :description="t(`${NS}.atlasEmpty`)" />
  </div>
</template>

<style scoped>
.atlas-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  margin-bottom: var(--bs-space-3);
}

.atlas-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
}

.atlas-search {
  max-width: 320px;
}

.atlas-stats {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.atlas-total {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.atlas-group {
  padding: var(--bs-space-3) var(--bs-space-4);
  margin-bottom: var(--bs-space-3);
}

.atlas-group-title {
  margin: 0 0 var(--bs-space-2);
  font-weight: 600;
}
</style>
