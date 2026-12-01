import { defineAsyncComponent, type App, type Component } from 'vue'
import { ElLoading } from 'element-plus/es/components/loading/index.mjs'

import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/autocomplete/style/css'
import 'element-plus/es/components/badge/style/css'
import 'element-plus/es/components/breadcrumb/style/css'
import 'element-plus/es/components/breadcrumb-item/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/card/style/css'
import 'element-plus/es/components/checkbox/style/css'
import 'element-plus/es/components/checkbox-group/style/css'
import 'element-plus/es/components/col/style/css'
import 'element-plus/es/components/collapse/style/css'
import 'element-plus/es/components/collapse-item/style/css'
import 'element-plus/es/components/config-provider/style/css'
import 'element-plus/es/components/date-picker/style/css'
import 'element-plus/es/components/descriptions/style/css'
import 'element-plus/es/components/descriptions-item/style/css'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/divider/style/css'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/dropdown/style/css'
import 'element-plus/es/components/dropdown-item/style/css'
import 'element-plus/es/components/dropdown-menu/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/form-item/style/css'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/link/style/css'
import 'element-plus/es/components/menu/style/css'
import 'element-plus/es/components/menu-item/style/css'
import 'element-plus/es/components/option/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/popconfirm/style/css'
import 'element-plus/es/components/popover/style/css'
import 'element-plus/es/components/radio/style/css'
import 'element-plus/es/components/radio-button/style/css'
import 'element-plus/es/components/radio-group/style/css'
import 'element-plus/es/components/row/style/css'
import 'element-plus/es/components/segmented/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/sub-menu/style/css'
import 'element-plus/es/components/switch/style/css'
import 'element-plus/es/components/tab-pane/style/css'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import 'element-plus/es/components/tabs/style/css'
import 'element-plus/es/components/tag/style/css'
import 'element-plus/es/components/timeline/style/css'
import 'element-plus/es/components/timeline-item/style/css'
import 'element-plus/es/components/tooltip/style/css'
import 'element-plus/es/components/tree/style/css'
import 'element-plus/es/components/tree-select/style/css'
import 'element-plus/es/components/upload/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/loading/style/css'

const loaders: Record<string, () => Promise<Component>> = {
  ElAlert: () => import('element-plus/es/components/alert/index.mjs').then((m) => m.default),
  ElAutocomplete: () => import('element-plus/es/components/autocomplete/index.mjs').then((m) => m.default),
  ElBadge: () => import('element-plus/es/components/badge/index.mjs').then((m) => m.default),
  ElBreadcrumb: () => import('element-plus/es/components/breadcrumb/index.mjs').then((m) => m.default),
  ElBreadcrumbItem: () => import('element-plus/es/components/breadcrumb/index.mjs').then((m) => m.default),
  ElButton: () => import('element-plus/es/components/button/index.mjs').then((m) => m.default),
  ElCard: () => import('element-plus/es/components/card/index.mjs').then((m) => m.default),
  ElCheckbox: () => import('element-plus/es/components/checkbox/index.mjs').then((m) => m.default),
  ElCheckboxGroup: () => import('element-plus/es/components/checkbox/index.mjs').then((m) => m.default),
  ElCol: () => import('element-plus/es/components/col/index.mjs').then((m) => m.default),
  ElCollapse: () => import('element-plus/es/components/collapse/index.mjs').then((m) => m.default),
  ElCollapseItem: () => import('element-plus/es/components/collapse/index.mjs').then((m) => m.default),
  ElConfigProvider: () => import('element-plus/es/components/config-provider/index.mjs').then((m) => m.default),
  ElDatePicker: () => import('element-plus/es/components/date-picker/index.mjs').then((m) => m.default),
  ElDescriptions: () => import('element-plus/es/components/descriptions/index.mjs').then((m) => m.default),
  ElDescriptionsItem: () => import('element-plus/es/components/descriptions/index.mjs').then((m) => m.default),
  ElDialog: () => import('element-plus/es/components/dialog/index.mjs').then((m) => m.default),
  ElDivider: () => import('element-plus/es/components/divider/index.mjs').then((m) => m.default),
  ElDrawer: () => import('element-plus/es/components/drawer/index.mjs').then((m) => m.default),
  ElDropdown: () => import('element-plus/es/components/dropdown/index.mjs').then((m) => m.default),
  ElDropdownItem: () => import('element-plus/es/components/dropdown/index.mjs').then((m) => m.default),
  ElDropdownMenu: () => import('element-plus/es/components/dropdown/index.mjs').then((m) => m.default),
  ElEmpty: () => import('element-plus/es/components/empty/index.mjs').then((m) => m.default),
  ElForm: () => import('element-plus/es/components/form/index.mjs').then((m) => m.default),
  ElFormItem: () => import('element-plus/es/components/form/index.mjs').then((m) => m.default),
  ElIcon: () => import('element-plus/es/components/icon/index.mjs').then((m) => m.default),
  ElInput: () => import('element-plus/es/components/input/index.mjs').then((m) => m.default),
  ElInputNumber: () => import('element-plus/es/components/input-number/index.mjs').then((m) => m.default),
  ElLink: () => import('element-plus/es/components/link/index.mjs').then((m) => m.default),
  ElMenu: () => import('element-plus/es/components/menu/index.mjs').then((m) => m.default),
  ElMenuItem: () => import('element-plus/es/components/menu/index.mjs').then((m) => m.default),
  ElOption: () => import('element-plus/es/components/select/index.mjs').then((m) => m.default),
  ElPagination: () => import('element-plus/es/components/pagination/index.mjs').then((m) => m.default),
  ElPopconfirm: () => import('element-plus/es/components/popconfirm/index.mjs').then((m) => m.default),
  ElPopover: () => import('element-plus/es/components/popover/index.mjs').then((m) => m.default),
  ElRadio: () => import('element-plus/es/components/radio/index.mjs').then((m) => m.default),
  ElRadioButton: () => import('element-plus/es/components/radio/index.mjs').then((m) => m.default),
  ElRadioGroup: () => import('element-plus/es/components/radio/index.mjs').then((m) => m.default),
  ElRow: () => import('element-plus/es/components/row/index.mjs').then((m) => m.default),
  ElSegmented: () => import('element-plus/es/components/segmented/index.mjs').then((m) => m.default),
  ElSelect: () => import('element-plus/es/components/select/index.mjs').then((m) => m.default),
  ElSubMenu: () => import('element-plus/es/components/menu/index.mjs').then((m) => m.default),
  ElSwitch: () => import('element-plus/es/components/switch/index.mjs').then((m) => m.default),
  ElTabPane: () => import('element-plus/es/components/tabs/index.mjs').then((m) => m.default),
  ElTable: () => import('element-plus/es/components/table/index.mjs').then((m) => m.default),
  ElTableColumn: () => import('element-plus/es/components/table/index.mjs').then((m) => m.default),
  ElTabs: () => import('element-plus/es/components/tabs/index.mjs').then((m) => m.default),
  ElTag: () => import('element-plus/es/components/tag/index.mjs').then((m) => m.default),
  ElTimeline: () => import('element-plus/es/components/timeline/index.mjs').then((m) => m.default),
  ElTimelineItem: () => import('element-plus/es/components/timeline/index.mjs').then((m) => m.default),
  ElTooltip: () => import('element-plus/es/components/tooltip/index.mjs').then((m) => m.default),
  ElTree: () => import('element-plus/es/components/tree/index.mjs').then((m) => m.default),
  ElTreeSelect: () => import('element-plus/es/components/tree-select/index.mjs').then((m) => m.default),
  ElUpload: () => import('element-plus/es/components/upload/index.mjs').then((m) => m.default),
}

export function setupElementPlus(app: App) {
  for (const [name, loader] of Object.entries(loaders)) {
    app.component(name, defineAsyncComponent(loader))
  }
  app.use(ElLoading)
}
