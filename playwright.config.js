const {defineConfig} = require('@playwright/test');
const baseURL = 'http://127.0.0.1:8764';
const python = process.env.E2E_PYTHON || (process.platform === 'win32' ? require('path').resolve('.venv/Scripts/python.exe') : 'python');
module.exports = defineConfig({
  testDir: './tests/e2e', workers: 1, reporter: 'list',
  use: {baseURL, locale:'ru-RU', viewport:{width:1440,height:940},
        channel:process.env.E2E_CHANNEL || undefined},
  webServer: {command: '"'+python+'"'+' tests/e2e/server.py', url:baseURL+'/health/', reuseExistingServer:false}
});

