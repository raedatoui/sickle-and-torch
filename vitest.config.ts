import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';

const resolve = (file: string) => fileURLToPath(new URL(file, import.meta.url));

// Website unit tests: `pnpm test`. Browser tests live in e2e/ and run in the Docker stack.
export default defineConfig({
    test: {
        projects: [
            {
                root: resolve('./apps/web'),
                resolve: {
                    alias: [{ find: /^@\//, replacement: resolve('./apps/web/src/') }],
                },
                // The Tailwind config is for Next; tests do not process styles.
                css: { postcss: {} },
                test: {
                    name: 'web',
                    environment: 'jsdom',
                    include: ['test/**/*.test.{ts,tsx}'],
                    setupFiles: ['test/setup.ts'],
                },
            },
        ],
    },
});
