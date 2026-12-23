<template>
  <section class="inbox" :aria-label="$t('home.inbox.title')" :aria-busy="busy">
    <div class="tools">
      <strong>{{ $t('home.inbox.title') }}</strong>
      <router-link :to="{ name: 'ExecutionQualityLoop' }">{{ $t('home.inbox.decisions') }}</router-link>
      <router-link v-if="qualityEnabled" :to="{ name: 'QualityProfiles' }">{{ $t('home.inbox.maintenance') }}</router-link>
      <router-link v-if="userStore.isAdmin" :to="{ name: 'AppDeviceList' }">{{ $t('home.inbox.devices') }}</router-link>
      <button type="button" :disabled="busy" @click="load">{{ $t(error ? 'home.inbox.error' : 'home.inbox.refresh') }}</button>
    </div>
    <div v-if="cards.length" class="queue">
      <router-link v-for="card in cards" :key="card.key" :to="{ name: destinations[card.key] }">
        <strong>{{ card.count }}</strong>{{ $t(`home.inbox.${card.key}`) }}
      </router-link>
    </div>
  </section>
</template>

<script setup>
import { ref, onBeforeUnmount, onMounted } from 'vue'
import { useUserStore } from '@/stores/user'
import api from '@/utils/api'

defineProps({ qualityEnabled: Boolean })
const userStore = useUserStore()
const destinations = {
  plans: 'Executions', reviews: 'Reviews', assigned: 'DefectList', verify: 'DefectList',
  failed: 'UnifiedTaskCenter', severe: 'DefectList', unassigned: 'DefectList', queued: 'UnifiedTaskCenter',
}
const cards = ref([])
const busy = ref(false)
const error = ref(false)
let sequence = 0
async function load() {
  const request = ++sequence
  const actor = userStore.user?.id
  const session = userStore.getSessionGeneration()
  busy.value = true
  error.value = false
  cards.value = []
  try {
    const { data } = await api.get('/executions/my-work/')
    if (request !== sequence) return
    if (String(data.actor) !== String(actor) || userStore.user?.id !== actor || session !== userStore.getSessionGeneration()) {
      throw new Error('Session changed')
    }
    cards.value = data.cards.filter(row => Object.hasOwn(destinations, row.key))
  } catch {
    if (request === sequence) error.value = true
  } finally {
    if (request === sequence) busy.value = false
  }
}
onMounted(load)
onBeforeUnmount(() => { sequence++ })
</script>

<style scoped>
.inbox { margin: 0 auto 24px; padding: 16px 20px; background: var(--el-bg-color); border: 1px solid var(--el-border-color-lighter); border-radius: 14px; color: var(--el-text-color-primary); text-align: left; }
.tools, .queue { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 20px; font-size: 14px; }
.tools strong { margin-right: auto; font-size: 16px; }
.tools a, .tools button { color: var(--el-color-primary); background: transparent; border: 0; cursor: pointer; font: inherit; }
.queue { margin-top: 14px; }
.queue a { display: flex; align-items: center; gap: 8px; color: var(--el-text-color-regular); text-decoration: none; }
.queue a:hover, .queue a:focus-visible { color: var(--el-color-primary); text-decoration: underline; }
.queue strong { font-size: 19px; font-variant-numeric: tabular-nums; }
</style>
