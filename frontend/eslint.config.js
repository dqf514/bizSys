import js from '@eslint/js'
import globals from 'globals'
import pluginVue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'
import prettier from 'eslint-config-prettier'

export default [
  { ignores: ['dist/**', 'node_modules/**', 'src/styles/tokens.css', 'src/styles/element-vars.css'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...pluginVue.configs['flat/recommended'],
  {
    files: ['**/*.{ts,vue}'],
    languageOptions: {
      ecmaVersion: 2022,
      globals: { ...globals.browser, ...globals.node },
      parserOptions: {
        parser: tseslint.parser,
        extraFileExtensions: ['.vue'],
      },
    },
    rules: {
      'vue/multi-word-component-names': 'off',
      'vue/attributes-order': 'off',
      'vue/max-attributes-per-line': 'off',
      'vue/singleline-html-element-content-newline': 'off',
      'vue/html-self-closing': 'off',
      'vue/require-default-prop': 'off',
      'vue/require-explicit-emits': 'off',
      // 默认 **error**：新增代码不得再引入 `any`（此前是 off，227 处强转长期未被发现）。
      // 存量 58 个文件（81 处，绝大多数是列表页的 `ref<Record<string, any>>` searchModel）
      // 由下面的 overrides 临时豁免 —— 见该处说明。
      '@typescript-eslint/no-explicit-any': 'error',
      '@typescript-eslint/no-unused-vars': ['warn', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
      'no-console': ['warn', { allow: ['warn', 'error'] }],
    },
  },

  {
    /**
     * `@typescript-eslint/no-explicit-any` 的**存量基线**（58 个文件 / 81 处）。
     *
     * 实测全仓 81 处 `any`，超过 50 条的阈值，所以本轮**不开** `recommendedTypeChecked`
     * （那会一次性冒出大量 `no-unsafe-*` 错误），只把 `no-explicit-any` 从 off 提到 error，
     * 并把存量文件显式豁免 —— 新文件 / 新代码从此不许再写 `any`，存量债务可见可数。
     *
     * 绝大多数是列表页的 `const searchModel = ref<Record<string, any>>({...})`。
     * 直接改成 `Record<string, unknown>` 会让 `searchModel.value.q || undefined` 变成
     * `unknown` 并级联出一批类型错误，需要单独一轮配合 SearchBar 的类型一起改。
     *
     * 清理完一个文件就把它的路径从这里删掉；这份清单只许变短。
     */
    files: [
      'src/modules/admin/pages/AiKnowledge.vue',
      'src/modules/admin/pages/AuditLogList.vue',
      'src/modules/admin/pages/RoleList.vue',
      'src/modules/admin/pages/UserList.vue',
      'src/modules/approval/pages/TodoList.vue',
      'src/modules/asset/pages/BomList.vue',
      'src/modules/asset/pages/DisposalList.vue',
      'src/modules/asset/pages/EquipmentList.vue',
      'src/modules/asset/pages/FixedAssetList.vue',
      'src/modules/asset/pages/InventoryItemList.vue',
      'src/modules/asset/pages/MaterialList.vue',
      'src/modules/asset/pages/PrototypeList.vue',
      'src/modules/asset/pages/PrototypeLoanList.vue',
      'src/modules/asset/pages/PurchaseOrderList.vue',
      'src/modules/asset/pages/ReceiptList.vue',
      'src/modules/asset/pages/StockCountList.vue',
      'src/modules/asset/pages/StockLedgerList.vue',
      'src/modules/contract/pages/ContractList.vue',
      'src/modules/crm/components/PartnerAccountPanel.vue',
      'src/modules/crm/pages/CustomerAccountList.vue',
      'src/modules/crm/pages/CustomerList.vue',
      'src/modules/crm/pages/PartnerStaffList.vue',
      'src/modules/finance/pages/InvoiceList.vue',
      'src/modules/finance/pages/PaymentList.vue',
      'src/modules/finance/pages/SettlementList.vue',
      'src/modules/hr/pages/AuthorizationList.vue',
      'src/modules/hr/pages/PersonnelAffairsList.vue',
      'src/modules/hr/pages/PositionList.vue',
      'src/modules/hr/pages/StaffList.vue',
      'src/modules/hr/pages/TimesheetFill.vue',
      'src/modules/message/pages/MessageCenter.vue',
      'src/modules/oa/pages/AdminInstances.vue',
      'src/modules/oa/pages/MyInstances.vue',
      'src/modules/oa/pages/Related.vue',
      'src/modules/oa/pages/WorkApplyList.vue',
      'src/modules/procurement/pages/PurchaseContractList.vue',
      'src/modules/procurement/pages/PurchaseRequestList.vue',
      'src/modules/procurement/pages/StockOrderList.vue',
      'src/modules/procurement/pages/TenderList.vue',
      'src/modules/production/components/ScheduleGantt.vue',
      'src/modules/production/pages/ScheduleBoard.vue',
      'src/modules/project/components/ProjectGantt.vue',
      'src/modules/project/pages/ProjectList.vue',
      'src/modules/report/pages/ReportList.vue',
      'src/modules/safety/pages/InspectionList.vue',
      'src/modules/sales/pages/QuotationList.vue',
      'src/modules/task/components/TaskGantt.vue',
      'src/modules/task/pages/EntrustList.vue',
      'src/modules/task/pages/SampleList.vue',
      'src/modules/task/pages/TaskList.vue',
      'src/modules/visitor/pages/AccessLogList.vue',
      'src/modules/visitor/pages/AlertList.vue',
      'src/modules/visitor/pages/BlacklistList.vue',
      'src/modules/visitor/pages/CredentialList.vue',
      'src/modules/visitor/pages/HandoverList.vue',
      'src/modules/visitor/pages/NdaList.vue',
      'src/modules/visitor/pages/VisitList.vue',
      'src/modules/visitor/pages/ZoneList.vue',
    ],
    rules: {
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },
  {
    files: ['scripts/**/*.mjs'],
    languageOptions: {
      globals: { ...globals.node },
    },
  },
  prettier,
]
