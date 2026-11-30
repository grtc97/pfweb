import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
    plugins: [react()],
    test: {
        environment: 'jsdom',
        setupFiles: ['./src/test/setup.ts'],
        coverage: {
            provider: 'v8',
            include: ['src/**/*.{ts,tsx}'],
            exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/vite-env.d.ts'],
            reporter: ['text-summary', 'text'],
            // CI fails if coverage drops below these (it was ~95% when added).
            thresholds: { lines: 85, statements: 85, functions: 85, branches: 80 },
        },
    },
})
