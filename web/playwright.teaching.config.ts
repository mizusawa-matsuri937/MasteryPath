import { config } from './playwright.config'

export default { ...config(true), testDir: './e2e/teaching', timeout: 125_000,
  use: { ...config(true).use, actionTimeout: 9_000 } }
