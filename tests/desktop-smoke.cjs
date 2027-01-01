// 在临时项目中运行真实窗口，不读取开发机账户或连接 Android。
const { app } = require('electron')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { setTimeout: wait } = require('node:timers/promises')

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'Blue Trader-'))
const source = path.dirname(__dirname)
app.setPath('userData', root)
process.env.BLUE_TRADER_SDK = path.join(root, 'missing-sdk')
process.env.BLUE_TRADER_PYTHON = process.platform === 'win32' ? 'python.exe' : 'python3'
for (const file of ['trader', 'ui/dist', 'ui/preload.cjs', 'ui/electron.cjs', 'ui/display.cjs']) {
  fs.cpSync(path.join(source, file), path.join(root, file), { recursive: true })
}
fs.writeFileSync(path.join(root, 'trading.json'), JSON.stringify({ mode: 'simulation' }))
fs.writeFileSync(path.join(root, 'STOP'), '')
process.chdir(root)
setTimeout(() => app.exit(1), 25000)
app.once('browser-window-created', (_, win) => {
  const web = win.webContents
  web.once('did-finish-load', async () => {
    try {
      const call = data => web.executeJavaScript('window.blueTrader.request(' + JSON.stringify(data) + ')')
      for (let i = 0; i < 80; i++) {
        if (await web.executeJavaScript("document.body.innerText.includes('已与本机配置同步')")) break
        await wait(100)
      }
      const before = await call({ action: 'load' })
      assert.equal(before.mode, 'simulation', before.error)
      assert.equal(await web.executeJavaScript('typeof require'), 'undefined')
      assert.ok((await call({ action: 'buy' })).error)
      assert.match((await call({ action: 'frame' })).error, /连接/)
      const saved = await call({ action: 'add', before, name: '测试账户', mode: 'simulation', tail: '0001' })
      assert.equal(saved.accounts[0].name, '测试账户')
      assert.deepEqual(await call({ action: 'load' }), saved)
      await wait(800)
      assert.match(await web.executeJavaScript('document.body.innerText'), /模拟交易/)
      const screenshot = await web.capturePage()
      assert.ok(screenshot.toPNG().length > 10000)
      if (process.env.BLUE_TRADER_SCREENSHOT) fs.writeFileSync(process.env.BLUE_TRADER_SCREENSHOT, screenshot.toPNG())
      console.log('Electron window, isolated IPC and UTF-8 settings passed')
      app.exit(0)
    } catch (error) {
      console.error(error)
      app.exit(1)
    }
  })
})
app.on('quit', () => {
  process.chdir(source)
  try { fs.rmSync(root, { force: true, recursive: true, maxRetries: 2 }) }
  catch { console.warn('临时目录仍被桌面进程使用', root) }
})
require(path.join(root, 'ui/electron.cjs'))
