<script setup lang="ts">
defineProps<{ status: string; label: string }>()
</script>

<template><span class="status-tag" :class="'status-' + status">{{ label }}</span></template>
