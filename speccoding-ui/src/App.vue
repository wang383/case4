<template>
  <el-container style="min-height: 100vh; background: #f5f7fa;">
    <el-header style="background: #409eff; display: flex; align-items: center; padding: 0 32px;">
      <span style="color: #fff; font-size: 20px; font-weight: bold;">⚡ SpecCoding</span>
      <span style="color: #d0e8ff; font-size: 13px; margin-left: 12px;">需求 → 代码 全自动化</span>
    </el-header>

    <el-main style="max-width: 900px; margin: 0 auto; width: 100%; padding: 32px 16px;">
      <el-card shadow="never">
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="需求输入">
            <el-input
              v-model="input"
              type="textarea"
              :rows="5"
              placeholder="请输入需求描述，例如：用户需要一个登录功能，支持手机号和密码登录..."
            />
          </el-form-item>

          <el-form-item label="处理模式">
            <el-radio-group v-model="mode">
              <el-radio value="auto">自动识别</el-radio>
              <el-radio value="prd">生成 PRD</el-radio>
              <el-radio value="techplan">技术方案</el-radio>
              <el-radio value="code">生成代码</el-radio>
              <el-radio value="qa">测试用例</el-radio>
              <el-radio value="unittest">单元测试</el-radio>
              <el-radio value="review">代码审查</el-radio>
            </el-radio-group>
          </el-form-item>

          <el-form-item>
            <el-button type="primary" :loading="loading" @click="submit" style="width: 120px;">
              {{ loading ? '处理中...' : '开始处理' }}
            </el-button>
            <el-button @click="reset" style="margin-left: 8px;">清空</el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <el-card v-if="result" shadow="never" style="margin-top: 24px;">
        <template #header>
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <span>处理结果 <el-tag size="small" type="success">{{ resultMode }}</el-tag></span>
            <el-button size="small" @click="copyResult">复制</el-button>
          </div>
        </template>
        <ResultView :data="result" :mode="resultMode" />
      </el-card>

      <el-alert v-if="error" :title="error" type="error" show-icon style="margin-top: 24px;" />
    </el-main>
  </el-container>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import ResultView from './components/ResultView.vue'

const input = ref('')
const mode = ref('auto')
const loading = ref(false)
const result = ref(null)
const resultMode = ref('')
const error = ref('')

async function submit() {
  if (!input.value.trim()) {
    ElMessage.warning('请输入需求内容')
    return
  }
  loading.value = true
  error.value = ''
  result.value = null
  try {
    const res = await fetch('http://localhost:8000/api/process', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ input: input.value, mode: mode.value === 'auto' ? null : mode.value })
    })
    const data = await res.json()
    if (data.success) {
      result.value = data.result
      resultMode.value = data.mode
    } else {
      error.value = data.error || '处理失败'
    }
  } catch (e) {
    error.value = '无法连接后端，请确认后端已启动（端口 8000）'
  } finally {
    loading.value = false
  }
}

function reset() {
  input.value = ''
  result.value = null
  error.value = ''
}

function copyResult() {
  navigator.clipboard.writeText(JSON.stringify(result.value, null, 2))
  ElMessage.success('已复制到剪贴板')
}
</script>
