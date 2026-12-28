import { config } from './playwright.config'
export default { ...config(true), testDir: './e2e/models', timeout: 150_000 }
