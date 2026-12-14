<script setup lang="ts">
/**
 * 行内标记渲染（`**加粗**` / `` `代码` `` / `[文字](链接)`）。
 *
 * 刻意**不用 `v-html`**：token 由 `markdown.ts::inlineTokens` 解析，模板只做元素选择，
 * 文本一律走 `{{ }}` 插值（自动转义），因此不引入 XSS 面，也过 ESLint 的 `vue/no-v-html`。
 */
import { computed } from 'vue'
import { inlineTokens } from '../markdown'

defineOptions({ name: 'MdInline' })

const props = defineProps<{ text: string }>()

const tokens = computed(() => inlineTokens(props.text ?? ''))
</script>

<template>
  <template v-for="(tok, index) in tokens" :key="index">
    <code v-if="tok.type === 'code'" class="md-code">{{ tok.text }}</code>
    <strong v-else-if="tok.type === 'strong'">{{ tok.text }}</strong>
    <a v-else-if="tok.type === 'link'" :href="tok.href" target="_blank" rel="noopener">{{ tok.text }}</a>
    <template v-else>{{ tok.text }}</template>
  </template>
</template>

<style scoped>
.md-code {
  padding: 1px 4px;
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-fill-light);
  font-size: 0.92em;
}
</style>
