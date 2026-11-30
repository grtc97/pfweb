// Lint rules for the frontend (TypeScript + React). Formatting is left to
// Prettier (.prettierrc.json); this only catches likely bugs.
import js from '@eslint/js'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import globals from 'globals'
import tseslint from 'typescript-eslint'

export default tseslint.config(
    { ignores: ['dist', 'dist-ssr', 'coverage'] },
    {
        files: ['**/*.{ts,tsx}'],
        extends: [js.configs.recommended, ...tseslint.configs.recommended],
        languageOptions: {
            ecmaVersion: 2022,
            globals: globals.browser,
        },
        plugins: {
            'react-hooks': reactHooks,
            'react-refresh': reactRefresh,
        },
        rules: {
            ...reactHooks.configs.recommended.rules,
            // Helpers are deliberately exported next to their components (and
            // tested); this rule only affects dev hot-reload speed.
            'react-refresh/only-export-components': 'off',
            '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
        },
    },
    {
        // Build scripts run in Node.
        files: ['scripts/**/*.mjs', '*.config.{js,ts}'],
        languageOptions: { globals: globals.node },
    },
)
