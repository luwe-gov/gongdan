import { createRouter, createWebHistory } from 'vue-router'
import { currentUser } from './api'
import Shell from './Shell.vue'
import Login from './Login.vue'
import Home from './Home.vue'
import TicketList from './TicketList.vue'
import TicketCreate from './TicketCreate.vue'
import TicketDetail from './TicketDetail.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: Login },
    { path: '/forgot-password', name: 'forgot', component: () => import('./AccountPassword.vue') },
    { path: '/reset-password', name: 'reset', component: () => import('./AccountPassword.vue') },
    {
      path: '/',
      component: Shell,
      children: [
        { path: '', redirect: '/home' },
        { path: 'home', name: 'home', component: Home },
        { path: 'tickets', name: 'tickets', component: TicketList },
        { path: 'tickets/pending', name: 'mail', meta: { label: '待人工建单' }, component: () => import('./MailQueue.vue') },
        { path: 'tickets/batch', name: 'batch', meta: { label: '批量建单' }, component: () => import('./ImportWorkspace.vue') },
        { path: 'imports', name: 'imports', meta: { label: '历史导入' }, component: () => import('./ImportWorkspace.vue') },
        { path: 'assets', name: 'assets', meta: { label: '资产' }, component: () => import('./AssetWorkspace.vue') },
        { path: 'customers', name: 'customers', meta: { label: '门店' }, component: () => import('./CustomerWorkspace.vue') },
        { path: 'reports', name: 'reports', meta: { label: '报表' }, component: () => import('./Reports.vue') },
        { path: 'me/password', name: 'change-password', meta: { label: '修改密码' }, component: () => import('./AccountPassword.vue') },
        { path: 'notifications', name: 'notifications', meta: { label: '通知' }, component: () => import('./Notifications.vue') },
        { path: 'settings', name: 'settings', meta: { label: '设置' }, component: () => import('./Settings.vue') },
        { path: 'tickets/new', name: 'create', component: TicketCreate },
        { path: 'tickets/:number(\\d+)', name: 'ticket', component: TicketDetail },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/home' },
  ],
})

router.beforeEach((to) => {
  if (!['login', 'forgot', 'reset'].includes(String(to.name)) && !currentUser()) return { name: 'login', query: { next: to.fullPath } }
  if (to.name === 'login' && currentUser()) return { name: 'home' }
})
