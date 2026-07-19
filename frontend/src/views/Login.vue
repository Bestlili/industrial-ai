<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { authApi } from '@/api'

const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')
const loading = ref(false)

async function handleLogin() {
  error.value = ''
  if (!username.value || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }
  loading.value = true
  try {
    const res = await authApi.login(username.value, password.value)
    if (res.code === 'OK' && res.data) {
      localStorage.setItem('token', res.data.token)
      localStorage.setItem('role', res.data.role)
      localStorage.setItem('username', res.data.username)
      router.push('/dashboard')
    } else {
      error.value = res.message || '用户名或密码错误'
    }
  } catch {
    // 开发期后端未就绪时的 mock 兜底（Day5 后端就绪后移除）
    if (username.value === 'admin' && password.value === 'admin123') {
      localStorage.setItem('token', 'mock-jwt-admin')
      localStorage.setItem('role', 'admin')
      localStorage.setItem('username', username.value)
      router.push('/dashboard')
    } else if (username.value === 'operator' && password.value === 'op123') {
      localStorage.setItem('token', 'mock-jwt-operator')
      localStorage.setItem('role', 'operator')
      localStorage.setItem('username', username.value)
      router.push('/dashboard')
    } else {
      error.value = '用户名或密码错误，请重试'
    }
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="min-h-screen grid-scan flex items-center justify-center relative overflow-hidden">
    <!-- 背景光晕 -->
    <div class="absolute w-96 h-96 rounded-full opacity-5" style="top: 25%; left: 25%; background: radial-gradient(circle, #00c8f8, transparent);" />
    <div class="absolute w-80 h-80 rounded-full opacity-5" style="bottom: 25%; right: 25%; background: radial-gradient(circle, #00f0aa, transparent);" />

    <!-- 登录卡片 -->
    <div class="w-full max-w-sm relative" style="z-index: 10">
      <!-- 头部 -->
      <div class="text-center mb-8">
        <div class="flex items-center justify-center gap-3 mb-4">
          <div class="w-10 h-10 flex items-center justify-center relative" style="border: 1px solid rgba(0,200,248,0.4); border-radius: 2px;">
            <svg width="22" height="22" viewBox="0 0 22 22" fill="none">
              <rect x="1" y="1" width="8" height="8" stroke="#00c8f8" stroke-width="1.5" />
              <rect x="13" y="1" width="8" height="8" stroke="#00f0aa" stroke-width="1.5" />
              <rect x="1" y="13" width="8" height="8" stroke="#00f0aa" stroke-width="1.5" />
              <rect x="13" y="13" width="8" height="8" stroke="#00c8f8" stroke-width="1.5" fill="rgba(0,200,248,0.15)" />
            </svg>
            <div class="absolute w-2 h-2" style="top: -2px; left: -2px; border-top: 1px solid #00c8f8; border-left: 1px solid #00c8f8;" />
            <div class="absolute w-2 h-2" style="top: -2px; right: -2px; border-top: 1px solid #00c8f8; border-right: 1px solid #00c8f8;" />
            <div class="absolute w-2 h-2" style="bottom: -2px; left: -2px; border-bottom: 1px solid #00c8f8; border-left: 1px solid #00c8f8;" />
            <div class="absolute w-2 h-2" style="bottom: -2px; right: -2px; border-bottom: 1px solid #00c8f8; border-right: 1px solid #00c8f8;" />
          </div>
          <div>
            <div class="font-display font-700 text-xl tracking-widest" style="color: #00c8f8; letter-spacing: 0.15em;">EDGEVISION</div>
            <div class="text-xs tracking-widest" style="color: #64748b; letter-spacing: 0.2em;">INDUSTRIAL AI PLATFORM</div>
          </div>
        </div>
        <p class="text-xs" style="color: #64748b;">边缘AI工业质检与预测性维护系统</p>
      </div>

      <div class="panel p-6 corner-tl corner-tr" style="box-shadow: 0 0 40px rgba(0,200,248,0.06);">
        <div class="text-xs mb-5 flex items-center gap-2" style="color: #64748b;">
          <span class="anim-pulse-dot inline-block w-1.5 h-1.5 rounded-full" style="background: #00f0aa;" />
          OPERATOR LOGIN — SECURE CHANNEL
        </div>

        <form @submit.prevent="handleLogin" class="flex flex-col gap-4">
          <div>
            <label class="block text-xs mb-1.5 tracking-wider" style="color: #64748b;">用户名 / USERNAME</label>
            <input
              v-model="username"
              type="text"
              placeholder="admin / operator"
              class="w-full px-3 py-2.5 text-sm mono outline-none transition-all"
              style="background: rgba(0,200,248,0.04); border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #e2e8f0;"
              @focus="(e) => (e.target as HTMLInputElement).style.borderColor = 'rgba(0,200,248,0.6)'"
              @blur="(e) => (e.target as HTMLInputElement).style.borderColor = 'rgba(0,200,248,0.2)'"
            />
          </div>
          <div>
            <label class="block text-xs mb-1.5 tracking-wider" style="color: #64748b;">密码 / PASSWORD</label>
            <input
              v-model="password"
              type="password"
              placeholder="••••••••"
              class="w-full px-3 py-2.5 text-sm mono outline-none transition-all"
              style="background: rgba(0,200,248,0.04); border: 1px solid rgba(0,200,248,0.2); border-radius: 2px; color: #e2e8f0;"
              @focus="(e) => (e.target as HTMLInputElement).style.borderColor = 'rgba(0,200,248,0.6)'"
              @blur="(e) => (e.target as HTMLInputElement).style.borderColor = 'rgba(0,200,248,0.2)'"
            />
          </div>

          <div v-if="error" class="text-xs py-2 px-3 anim-slide-in" style="background: rgba(255,59,92,0.08); border: 1px solid rgba(255,59,92,0.3); border-radius: 2px; color: #ff3b5c;">
            ⚠ {{ error }}
          </div>

          <button
            type="submit"
            :disabled="loading"
            class="mt-1 py-2.5 text-sm font-600 tracking-widest transition-all relative overflow-hidden"
            style="background: loading ? 'rgba(0,200,248,0.1)' : 'rgba(0,200,248,0.15); border: 1px solid rgba(0,200,248,0.4); border-radius: 2px; color: #00c8f8; cursor: loading ? 'not-allowed' : 'pointer'; font-family: 'Rajdhani', sans-serif; letter-spacing: 0.15em;"
          >
            <span v-if="loading" class="flex items-center justify-center gap-2">
              <span class="inline-block w-3 h-3 border border-current border-t-transparent rounded-full" style="animation: spin 0.8s linear infinite;" />
              AUTHENTICATING...
            </span>
            <span v-else>AUTHENTICATE →</span>
          </button>
        </form>

        <div class="mt-5 pt-4 text-xs" style="border-top: 1px solid rgba(0,200,248,0.08); color: #475569;">
          <div class="mono">demo: admin / admin123 &nbsp;|&nbsp; operator / op123</div>
        </div>
      </div>

      <div class="mt-4 text-center text-xs mono" style="color: #334155;">
        SYS v2.4.1 · EDGE NODE: PI-04 · TLS 1.3 ENCRYPTED
      </div>
    </div>
  </div>
</template>

<style scoped>
@keyframes spin {
  to { transform: rotate(360deg); }
}
</style>
