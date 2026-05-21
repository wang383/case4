<template>
  <!-- PRD -->
  <template v-if="mode === 'prd' || isPrd">
    <el-descriptions :column="1" border>
      <el-descriptions-item v-for="(label, key) in prdFields" :key="key" :label="label">
        {{ data[key] }}
      </el-descriptions-item>
    </el-descriptions>
  </template>

  <!-- TechPlan -->
  <template v-else-if="mode === 'techplan' || isTechPlan">
    <el-descriptions :column="1" border>
      <el-descriptions-item v-for="(label, key) in techPlanFields" :key="key" :label="label">
        {{ data[key] }}
      </el-descriptions-item>
    </el-descriptions>
  </template>

  <!-- Code -->
  <template v-else-if="mode === 'code' || isCode">
    <el-tabs>
      <el-tab-pane label="接口定义">
        <pre class="code-block">{{ data.interfaceDefinition }}</pre>
      </el-tab-pane>
      <el-tab-pane label="业务实现">
        <pre class="code-block">{{ data.businessImplementation }}</pre>
      </el-tab-pane>
      <el-tab-pane label="数据访问层">
        <pre class="code-block">{{ data.dataAccessLayer }}</pre>
      </el-tab-pane>
      <el-tab-pane label="测试骨架">
        <pre class="code-block">{{ data.testSkeleton }}</pre>
      </el-tab-pane>
    </el-tabs>
    <div style="margin-top: 12px;">
      <el-tag v-for="p in data.generatedFilePaths" :key="p" style="margin: 4px;">{{ p }}</el-tag>
    </div>
  </template>

  <!-- QA TestSuite -->
  <template v-else-if="mode === 'qa' || isQa">
    <el-table :data="data.testCases" border>
      <el-table-column prop="category" label="类型" width="100">
        <template #default="{ row }">
          <el-tag :type="categoryType(row.category)" size="small">{{ row.category }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="testPoint" label="测试点" />
      <el-table-column prop="precondition" label="前置条件" />
      <el-table-column prop="steps" label="操作步骤" />
      <el-table-column prop="expectedResult" label="预期结果" />
    </el-table>
  </template>

  <!-- Unit Test -->
  <template v-else-if="mode === 'unittest' || isUnitTest">
    <p><strong>文件名：</strong>{{ data.className }}.groovy &nbsp;
      <el-tag size="small">{{ data.whenThenBlockCount }} 个 when/then 块</el-tag>
    </p>
    <pre class="code-block">{{ data.fileContent }}</pre>
  </template>

  <!-- Review -->
  <template v-else-if="mode === 'review' || isReview">
    <div v-for="(label, key) in reviewFields" :key="key" style="margin-bottom: 16px;">
      <div style="font-weight: bold; margin-bottom: 6px;">{{ label }}</div>
      <div v-if="data[key] && data[key].length">
        <el-tag
          v-for="(issue, i) in data[key]" :key="i"
          :type="severityType(issue.severity)"
          style="margin: 4px; height: auto; white-space: normal;"
        >
          [{{ issue.severity }}] {{ issue.description }} → {{ issue.suggestion }}
        </el-tag>
      </div>
      <span v-else style="color: #999; font-size: 13px;">无问题</span>
    </div>
  </template>

  <!-- Fallback: JSON -->
  <template v-else>
    <pre class="code-block">{{ JSON.stringify(data, null, 2) }}</pre>
  </template>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ data: Object, mode: String })

const prdFields = {
  background: '需求背景', targetUsers: '目标用户', businessFlow: '业务流程',
  boundaryConditions: '边界条件', acceptanceCriteria: '验收标准',
  risks: '风险点', clarificationNeeded: '待澄清问题'
}
const techPlanFields = {
  targetPlatform: '目标平台', systemImpact: '系统影响范围', moduleChanges: '模块改动点',
  apiDesign: '接口设计', dataModelChanges: '数据模型变化',
  testStrategy: '测试策略', deployRollbackPlan: '发布回滚方案'
}
const reviewFields = {
  codeQualityIssues: '代码质量', securityIssues: '安全风险',
  performanceIssues: '性能问题', designConsistencyIssues: '设计一致性',
  testCoverageIssues: '测试覆盖'
}

const isPrd = computed(() => props.data && 'background' in props.data)
const isTechPlan = computed(() => props.data && 'systemImpact' in props.data)
const isCode = computed(() => props.data && 'interfaceDefinition' in props.data)
const isQa = computed(() => props.data && 'testCases' in props.data)
const isUnitTest = computed(() => props.data && 'fileContent' in props.data)
const isReview = computed(() => props.data && 'codeQualityIssues' in props.data)

const categoryType = (c) => ({ NORMAL: 'success', BOUNDARY: 'warning', EXCEPTION: 'danger' }[c] || '')
const severityType = (s) => ({ HIGH: 'danger', MEDIUM: 'warning', LOW: 'info' }[s] || '')
</script>

<style scoped>
.code-block {
  background: #1e1e1e;
  color: #d4d4d4;
  padding: 16px;
  border-radius: 6px;
  font-size: 13px;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
