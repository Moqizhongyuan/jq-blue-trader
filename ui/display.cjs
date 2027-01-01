// Private stdin/stdout bridge to the local Android Emulator display.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const readline = require('node:readline')
const { promisify } = require('node:util')
const exec = promisify(require('node:child_process').execFile)
const grpc = require('@grpc/grpc-js')
const loader = require('@grpc/proto-loader')
const dir = 'state/android/'
const sdk = process.env.BLUE_TRADER_SDK || path.resolve(dir, 'sdk')
const windows = process.platform === 'win32'
const adb = path.join(sdk, 'platform-tools', windows ? 'adb.exe' : 'adb')
const dirs = windows ? [os.tmpdir(), path.join(os.homedir(), 'AppData/Local/Temp')]
  : [path.join(os.homedir(), 'Library/Caches/TemporaryItems'), os.tmpdir()]
function discovery() {
  const pid = fs.readFileSync(dir + 'emulator.pid', 'utf8').trim()
  if (!/^\d+$/.test(pid)) throw Error('模拟器进程无效')
  for (const base of new Set(dirs)) {
    const directory = path.join(base, 'avd', 'running')
    if (!fs.existsSync(directory)) continue
    const preferred = 'pid_' + pid + '.ini'
    const files = windows ? fs.readdirSync(directory).filter(name => /^pid_\d+\.ini$/.test(name)) : []
    for (const name of new Set([preferred, ...files])) {
      const file = path.join(directory, name)
      if (!fs.existsSync(file)) continue
      const data = fs.readFileSync(file, 'utf8')
      if (/^avd\.id=BlueTrader$/m.test(data) && /^port\.adb=5573$/m.test(data)
          && /^grpc\.port=15573$/m.test(data)) return data
    }
  }
  throw Error('模拟器未就绪')
}
const info = discovery()
const token = info.match(/^grpc\.token=(.+)$/m)?.[1]
if (!token || !/^grpc\.port=15573$/m.test(info)) throw Error('模拟器显示接口未就绪')
const schema = loader.loadSync(path.join(sdk, 'emulator/lib/emulator_controller.proto'))
const { EmulatorController } = grpc.loadPackageDefinition(schema).android.emulation.control
const client = new EmulatorController('127.0.0.1:15573', grpc.credentials.createInsecure())
const headers = new grpc.Metadata()
headers.set('authorization', 'Bearer ' + token)

async function focus() {
  const {stdout} = await exec(adb,
    ['-P','15038','-s','127.0.0.1:5573','shell','dumpsys','window','displays'], {timeout:2000, windowsHide:true})
  return stdout.match(/mCurrentFocus=Window\{(\w+) u0 /)?.[1]
}

async function frame() {
  const window = await focus()
  if (!window) throw Error('窗口未就绪')
  const start = Date.now()/1000
  // 仅在界面请求时取一帧，暂停和最小化期间不让模拟器持续编码 PNG。
  const data = await new Promise((resolve, reject) => {
    client.getScreenshot({format:0}, headers, {deadline:Date.now()+2000},
      (err, data) => err ? reject(err) : resolve(data))
  })
  if (!data.image?.length) throw Error('画面未就绪')
  return {window, start, width:data.format.width, height:data.format.height,
    embedded:true, png:data.image.toString('base64')}
}

function clipboard(method, value = {}) {
  return new Promise((resolve, reject) => {
    client[method](value, headers, {deadline:Date.now()+600},
      (err, result) => err ? reject(err) : resolve(result.text || ''))
  })
}

async function paste() {
  const {text, frame} = JSON.parse(fs.readFileSync(0, 'utf8'))
  const previous = await clipboard('getClipboard')
  const wait = () => new Promise(resolve => setTimeout(resolve, 40))
  try {
    await clipboard('setClipboard', {text})
    // Android 异步更新剪贴板，必须确认已生效才能发送粘贴键。
    for (let i = 0; i < 8; i++) {
      await wait()
      if (await clipboard('getClipboard') !== text) continue
      const current = await focus()
      const age = Date.now()/1000 - frame.start
      if (!current || current !== frame.window || age < 0 || age >= 2 || fs.existsSync('STOP')) break
      await exec(adb,
        ['-P','15038','-s','127.0.0.1:5573','shell','input','keyevent','KEYCODE_PASTE'], {timeout:1000, windowsHide:true})
      await wait()
      return
    }
    throw Error('未发送粘贴键')
  } finally {
    if (await clipboard('getClipboard') === text) await clipboard('setClipboard', {text:previous})
  }
}

if (require.main !== module) {
  module.exports = { frame, close: () => client.close() }
} else if (process.argv[2] === '--paste') {
  paste().catch(() => { process.exitCode = 1 }).finally(() => client.close())
} else {
  const input = readline.createInterface({input:process.stdin})
  input.on('line', async () => {
    try { console.log(JSON.stringify(await frame())) }
    catch (e) { console.log(JSON.stringify({error:'模拟器画面暂不可用',code:e.code})) }
  })
  input.on('close', () => client.close())
}
