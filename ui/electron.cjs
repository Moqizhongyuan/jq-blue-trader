const { app, BrowserWindow, ipcMain, Menu, screen } = require('electron')
const { execFile } = require('node:child_process')
const path = require('node:path')
const { pathToFileURL } = require('node:url')

const root = path.dirname(__dirname)
const page = path.join(__dirname, 'dist', 'index.html')
const settings = new Set(['load', 'read', 'add', 'remove', 'apply'])
const inputs = new Set(['gesture', 'key', 'keyboard'])
const mirror = new Set(['startup', 'connect', 'frame', ...inputs])
// 只有账户设置服务需要继承此变量，渲染、投屏和模拟器进程无需账户资料。
const accounts = process.env.BLUE_TRADER_ACCOUNTS
delete process.env.BLUE_TRADER_ACCOUNTS

function python(request) {
  const moduleName = settings.has(request.action) ? 'trader.panel' : 'trader.mirror'
  const env = { ...process.env }
  if (moduleName === 'trader.panel' && accounts !== undefined) env.BLUE_TRADER_ACCOUNTS = accounts
  return new Promise(resolve => {
    const child = execFile(process.env.BLUE_TRADER_PYTHON, ['-B', '-X', 'utf8', '-m', moduleName], {
      cwd: root, env, windowsHide: true, encoding: 'buffer', maxBuffer: 8000000,
      timeout: request.action === 'startup' ? 120000 : 30000
    }, (error, data) => {
      try {
        if (error) throw error
        const end = data.indexOf(10)
        const result = JSON.parse(data.subarray(0, end < 0 ? data.length : end).toString('utf8'))
        if (request.action === 'frame' && !result.error) {
          result.png = data.subarray(end + 1).toString('base64')
        }
        resolve(result)
      } catch {
        resolve({ error: '本地服务未响应，请检查 Python 环境' })
      }
    })
    child.stdin.on('error', () => resolve({ error: '本地服务连接中断' }))
    child.stdin.end(JSON.stringify(request))
  })
}

let fallbackUntil = 0
async function screenshot() {
  if (Date.now() >= fallbackUntil) {
    try {
      return await require('./display.cjs').frame()
    } catch {
      const key = require.resolve('./display.cjs')
      require.cache[key]?.exports.close()
      delete require.cache[key]
      fallbackUntil = Date.now() + 10000
    }
  }
  return python({ action: 'frame' })
}

app.setName('Blue Trader')
if (!app.requestSingleInstanceLock()) app.quit()
else app.whenReady().then(() => {
  const area = screen.getPrimaryDisplay().workAreaSize
  const win = new BrowserWindow({
    title: 'Blue Trader', width: Math.min(1120, area.width), height: Math.min(850, area.height),
    minWidth: 880, minHeight: 640, show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true,
      nodeIntegration: false, sandbox: true, partition: 'blue-trader'
    }
  })
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { role: 'editMenu' }
  ]))
  if (process.platform === 'win32') win.setMenuBarVisibility(false)
  app.on('second-instance', () => { if (win.isMinimized()) win.restore(); win.focus() })
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('will-navigate', event => event.preventDefault())
  win.webContents.session.setPermissionRequestHandler((_contents, _permission, done) => done(false))
  ipcMain.handle('trader:request', async (event, request) => {
    if (event.sender !== win.webContents || event.senderFrame !== win.webContents.mainFrame ||
        event.senderFrame.url !== pathToFileURL(page).href) return { error: '无效的窗口请求' }
    const action = request?.action
    if (action === 'runtime') return { embedded: true }
    if (!settings.has(action) && !mirror.has(action)) return { error: '不支持的操作' }
    if (inputs.has(action) && !win.isFocused()) return { error: '请先激活交易窗口' }
    if (action === 'frame') return screenshot()
    return python(request)
  })
  win.once('ready-to-show', () => win.show())
  win.loadFile(page)
})
app.on('window-all-closed', () => app.quit())
