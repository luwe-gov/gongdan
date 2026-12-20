import { createApp } from 'vue'
import {
  ElAlert, ElDatePicker, ElButton, ElCheckbox, ElDialog, ElDropdown, ElDropdownItem,
  ElDropdownMenu, ElEmpty, ElIcon, ElInput, ElLoading, ElOption, ElPagination,
  ElSelect, ElTable, ElTableColumn, ElTabPane, ElTabs, ElTag,
} from 'element-plus'
import 'element-plus/dist/index.css'
import App from './App.vue'
import { router } from './router'
import './style.css'

const app = createApp(App)
app.use(router).use(ElLoading)
for (const component of [
  ElAlert, ElDatePicker, ElButton, ElCheckbox, ElDialog, ElDropdown, ElDropdownItem,
  ElDropdownMenu, ElEmpty, ElIcon, ElInput, ElOption, ElPagination,
  ElSelect, ElTable, ElTableColumn, ElTabPane, ElTabs, ElTag,
]) {
  app.component(component.name!, component)
}
app.mount('#app')
