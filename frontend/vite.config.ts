import { defineConfig } from 'vite';
import { createMock } from './src/mock.ts';

export default defineConfig(() => {
  const target = process.env.FAIR_HIRE_API_TARGET;
  return {
    plugins: target ? [] : [{
      name: 'fair-hire-local-mock',
      configureServer(server) { server.middlewares.use(createMock()); },
    }],
    server: { proxy: target ? { '/api': { target } } : undefined },
  };
});
