<template>
  <el-card shadow="never" class="decision">
    <template #header>{{ t('execution.decision.title') }}</template>
    <div class="controls">
      <el-select v-model="selected" filterable remote clearable :remote-method="search" :loading="loadingBuilds"
        :placeholder="t('execution.decision.search')" style="width: min(100%, 440px)" @change="choose">
        <el-option v-for="build in builds" :key="build.id" :value="build.id"
          :label="`#${build.project} · ${build.build_number} · ${build.name}`" />
      </el-select>
      <el-radio-group v-model="scope" @change="load">
        <el-radio-button label="build">{{ t('execution.decision.build') }}</el-radio-button>
        <el-radio-button label="version" :disabled="!versionId">{{ t('execution.decision.version') }}</el-radio-button>
      </el-radio-group>
      <el-button :loading="loading" @click="refresh">{{ t('execution.decision.refresh') }}</el-button>
    </div>
    <p class="hint">{{ t('execution.decision.note') }}</p>
    <el-alert v-if="optionsError || error" type="error" :closable="false" :title="t('execution.decision.error')" />
    <div v-if="data">
      <el-alert :type="data.verdict === 'blocked' ? 'error' : data.verdict === 'review' ? 'info' : 'warning'"
        :closable="false" show-icon :title="t(`execution.decision.${data.verdict}`)" />
      <p>{{ t('execution.decision.totals', data) }}</p>
      <el-table :data="data.rows" stripe max-height="360">
        <el-table-column prop="job" label="Job" width="90" />
        <el-table-column prop="source" :label="t('execution.taskCenter.source')" width="100" />
        <el-table-column :label="t('execution.decision.outcome')" min-width="160">
          <template #default="{ row }">{{ row.first_status }} → {{ row.status }} (×{{ row.attempts }})</template>
        </el-table-column>
        <el-table-column :label="t('execution.decision.reason')" min-width="170">
          <template #default="{ row }">{{ t(`execution.decision.${row.reason}`) }}</template>
        </el-table-column>
        <el-table-column prop="policy" :label="t('execution.qualityLoop.policyVersion')" min-width="125" show-overflow-tooltip />
        <el-table-column min-width="225">
          <template #default="{ row }">
            <el-button link type="primary" @click="router.push({name: 'ExecutionEvidenceExplorer', query: {project: data.project, job: row.job}})">{{ t('execution.decision.proof') }}</el-button>
            <el-button link type="primary" @click="router.push({name: 'ExecutionFailureReview', query: {job: row.recovered ? row.first_job : row.job}})">{{ t('execution.decision.triage') }}</el-button>
            <el-button v-if="row.attempts > 1" link type="primary" @click="emit('compare', row.job, row.first_job)">{{ t('execution.qualityLoop.compareAction') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </el-card>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { listExecutionBuilds, getBuildDecision } from '@/api/executions'

const emit = defineEmits(['compare'])
const { t } = useI18n()
const router = useRouter()
const builds = ref([])
const selected = ref(null)
const versionId = ref(null)
const scope = ref('build')
const data = ref(null)
const error = ref(false)
const optionsError = ref(false)
const loading = ref(false)
const loadingBuilds = ref(false)
let request = 0
let lookup = 0
let keyword = ''

async function search(text = '') {
  keyword = text
  const generation = ++lookup
  loadingBuilds.value = true
  optionsError.value = false
  try {
    const response = await listExecutionBuilds({ search: text, page_size: 50, ordering: '-created_at' })
    if (lookup !== generation) return
    const rows = response.data?.results ?? response.data
    if (!Array.isArray(rows)) throw new Error('Invalid build list')
    builds.value = rows
  } catch {
    if (lookup === generation) {
      builds.value = []
      optionsError.value = true
    }
  } finally {
    if (lookup === generation) loadingBuilds.value = false
  }
}

function choose(id) {
  selected.value = id
  versionId.value = builds.value.find(item => item.id === id)?.version
  scope.value = 'build'
  return load()
}

async function load() {
  const generation = ++request
  data.value = null
  error.value = false
  loading.value = Boolean(selected.value)
  if (!selected.value) return
  try {
    const response = await getBuildDecision(selected.value, scope.value)
    if (generation !== request) return
    const result = response.data
    if (result?.build !== selected.value || result.scope !== scope.value || !Array.isArray(result.rows)) throw new Error('Invalid decision')
    data.value = result
    versionId.value = result.version
  } catch {
    if (generation === request) error.value = true
  } finally {
    if (generation === request) loading.value = false
  }
}

function refresh() {
  if (optionsError.value || !selected.value) return search(keyword)
  return load()
}

defineExpose({ refresh })
onMounted(() => search())
onBeforeUnmount(() => { request++; lookup++ })
</script>

<style scoped>
.decision { margin-bottom: 18px; }
.controls { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.hint { color: var(--el-text-color-secondary); font-size: 13px; }
</style>
