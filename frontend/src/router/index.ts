import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

// 路由守卫：未登录跳转 /login（对应 F8 JWT 鉴权）
const routes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: () => import('@/views/Login.vue') },
  {
    path: '/',
    component: () => import('@/components/Layout.vue'),
    children: [
      { path: '', redirect: '/dashboard' },
      { path: 'dashboard', name: 'dashboard', component: () => import('@/views/Dashboard.vue') },
      { path: 'agent', name: 'agent', component: () => import('@/views/Agent.vue') },
      { path: 'history', name: 'history', component: () => import('@/views/History.vue') },
      { path: 'reports', name: 'reports', component: () => import('@/views/Reports.vue') },
      { path: 'settings', name: 'settings', component: () => import('@/views/Settings.vue'), meta: { requireAdmin: true } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/login' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to, _from, next) => {
  const token = localStorage.getItem('token')
  const role = localStorage.getItem('role')
  if (to.name !== 'login' && !token) {
    next({ name: 'login' })
  } else if (to.meta.requireAdmin && role !== 'admin') {
    next({ name: 'dashboard' })
  } else if (to.name === 'login' && token) {
    next({ name: 'dashboard' })
  } else {
    next()
  }
})

export default router
