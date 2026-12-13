<script setup lang="ts">
/**
 * 看板区块卡（模型中心 0.39.0）。
 *
 * 只负责「标题 + 内容」这一种排版，标题由调用方给（文案一律走 i18n，本组件不写死）。
 * 沿用系统设置页的写法：`el-card shadow="never"` + `#header` 里包一层 `card-title`。
 */
withDefaults(
  defineProps<{
    title: string
    /** 标题右侧的补充说明（口径 / 基准日等） */
    hint?: string
  }>(),
  {
    hint: '',
  },
)
</script>

<template>
  <el-card shadow="never" class="mc-section">
    <template #header>
      <div class="mc-section-head">
        <span class="mc-section-title">{{ title }}</span>
        <span v-if="hint" class="mc-section-hint">{{ hint }}</span>
        <span class="mc-section-extra"><slot name="extra" /></span>
      </div>
    </template>
    <div class="mc-section-body">
      <slot />
    </div>
    <div v-if="$slots.footer" class="mc-section-foot">
      <slot name="footer" />
    </div>
  </el-card>
</template>

<style scoped>
.mc-section {
  flex-shrink: 0;
}

.mc-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--bs-space-2);
}

.mc-section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.mc-section-hint {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.mc-section-extra {
  margin-left: auto;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.mc-section-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  min-width: 0;
}

.mc-section-foot {
  margin-top: var(--bs-space-3);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
