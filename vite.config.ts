import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { execSync } from 'child_process'

// Get git info for version
const getGitInfo = () => {
  try {
    const commitHash = execSync('git rev-parse --short HEAD').toString().trim()
    const commitDate = execSync('git log -1 --format=%ci').toString().trim()
    return { commitHash, commitDate }
  } catch {
    return { commitHash: 'dev', commitDate: new Date().toISOString() }
  }
}

const gitInfo = getGitInfo()

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: '/blockblast-solver/',
  server: {
    port: 5175,
  },
  define: {
    __APP_VERSION__: JSON.stringify(gitInfo.commitHash),
    __BUILD_DATE__: JSON.stringify(gitInfo.commitDate),
  },
})
