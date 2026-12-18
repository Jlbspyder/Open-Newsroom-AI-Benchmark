import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import Admin from './Review'
import './review.css'

createRoot(document.getElementById('root')!).render(<StrictMode><Admin /></StrictMode>)
