import { createRoot } from 'react-dom/client'
import { App } from './App'
import './style.css'
import './paths/paths.css'
import './library/library.css'

createRoot(document.getElementById('root')!).render(<App />)
