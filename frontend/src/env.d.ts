/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<{}, {}, any>
  export default component
}

interface ImportMetaEnv {
  /** 边缘端 (Jetson) 基址，如 http://192.168.1.108:8080；空表示走 vite 代理 */
  readonly VITE_EDGE_HOST?: string
  /** 云端基址，如 http://localhost:8081；空表示走 vite 代理 */
  readonly VITE_CLOUD_HOST?: string
  /** vite 代理目标 - 边缘端 */
  readonly VITE_EDGE_PROXY?: string
  /** vite 代理目标 - 云端 */
  readonly VITE_CLOUD_PROXY?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
