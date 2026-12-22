import { resolve } from 'path'
import { defineConfig, externalizeDepsPlugin } from 'electron-vite'
import react from '@vitejs/plugin-react'

// Prevent Electron from running in Node CLI mode if inherited from IDE or parent shell
delete process.env.ELECTRON_RUN_AS_NODE

// In Ubuntu 24.04+ (Noble Numbat), AppArmor restricts unprivileged user namespaces by default,
// which requires Electron to run with --no-sandbox unless a custom AppArmor profile is configured.
if (process.platform === 'linux') {
  process.env.NO_SANDBOX = '1'
}

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: {
          index: resolve(__dirname, 'src/main/index.ts')
        }
      }
    }
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: {
          index: resolve(__dirname, 'src/preload/index.ts')
        }
      }
    }
  },
  renderer: {
    resolve: {
      alias: {
        '@': resolve(__dirname, 'src/renderer/src')
      }
    },
    plugins: [react()],
    build: {
      rollupOptions: {
        input: {
          index: resolve(__dirname, 'src/renderer/index.html')
        }
      }
    }
  }
})
