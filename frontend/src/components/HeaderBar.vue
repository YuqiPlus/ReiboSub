<template>
  <header class="topbar">
    <div class="topbar-leading">
      <button class="icon-button" type="button" aria-label="切换侧边栏" aria-controls="main-sidebar" :aria-expanded="sidebarOpen" @click="$emit('toggle-sidebar')"><AppIcon name="panel" /></button>
      <div class="topbar-heading" :class="{ 'has-task': taskTitle }">
        <span v-if="taskTitle" class="topbar-context">{{ title }}<span v-if="taskId" :title="taskId"> · 任务 {{ taskId.slice(0, 8) }}</span></span>
        <h1 :title="taskTitle || title">{{ taskTitle || title }}</h1>
      </div>
    </div>
    <span class="topbar-signature">ReiboSub <span>字幕工作空间</span></span>
  </header>
</template>

<script setup>
import AppIcon from './AppIcon.vue'
defineProps({ title: { type: String, default: 'ReiboSub' }, taskTitle: { type: String, default: '' }, taskId: { type: String, default: '' }, sidebarOpen: Boolean })
defineEmits(['toggle-sidebar'])
</script>
