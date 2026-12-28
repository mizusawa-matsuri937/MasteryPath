import { defineConfig } from '@playwright/test'

export function config(live: boolean) {
  const port = Number(process.env.MP_E2E_PORT || 15171)
  const baseURL = live ? (process.env.MP_E2E_URL || 'http://127.0.0.1:8000') : 'http://127.0.0.1:' + port
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(new URL(baseURL).hostname)) {
    throw new Error('浏览器测试只在本机的隔离实例上运行。')
  }
  return defineConfig({
    testDir: live ? './e2e/live' : './e2e/fixtures',
    reporter: 'line',
    timeout: 45_000,
    workers: 1,
    use: {
      baseURL, viewport: { width: 1280, height: 800 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai',
      ...(process.env.MP_CHROME_PATH
        ? { launchOptions: { executablePath: process.env.MP_CHROME_PATH } }
        : { channel: 'chrome' }),
      screenshot: 'only-on-failure',
    },
    webServer: live ? undefined : {
      command: 'npm run dev -- --port ' + port + ' --strictPort',
      url: baseURL,
      reuseExistingServer: !process.env.CI,
    },
  })
}

export default config(false)
