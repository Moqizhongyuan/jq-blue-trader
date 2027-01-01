import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { App, Button, ConfigProvider, Form, Input, Modal, Popover, Segmented, Select, Spin, Tooltip } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { BadgeCheck, Check, ChevronDown, CircleHelp, Fingerprint, FlaskConical, Landmark, Link2,
  MonitorPlay, Plus, RefreshCw, ScanLine, Settings2, ShieldCheck, Trash2, WalletCards } from 'lucide-react'
import { call } from './bridge'
import Mirror from './Mirror'
import './style.css'

const labels = { simulation: '模拟交易', live: '实盘交易' }
const follow = { name: '跟随同花顺', id: '', mode: 'simulation' }

function Summary({ saved }) {
  const account = saved?.accounts.find(a => a.mode === saved.mode && a.id === saved.account_ids[saved.mode])
  const live = saved?.mode === 'live'
  return <div className={'summary' + (live ? ' live' : '')}>
    <svg viewBox="0 0 500 165" preserveAspectRatio="none" aria-hidden="true">
      {Array.from({length: 27}, (_, i) => <path key={i}
        d={'M90 ' + (220-i*2) + ' C 260 ' + (218-i*7) + ' 315 ' + (20+i*7) + ' 528 ' + (2+i*3)}
        stroke="currentColor" strokeOpacity={0.18+i*.012} strokeWidth=".85" fill="none" />)}
    </svg>
    <div className="eyebrow"><i/>当前生效</div>
    <h1>{saved ? labels[saved.mode] : '读取配置中'}</h1>
    <div className="activeAccount"><WalletCards size={16}/>
      {account ? (live ? saved.broker : '模拟炒股') + '  ·  ' + account.name + '  •••• ' + account.tail :
        saved?.account_ids[saved.mode] ? '本机账户不存在，请重新选择' : live ? '平安证券 · 未指定尾号' : '跟随同花顺模拟账户'}
    </div>
  </div>
}

function Account({ account, broker }) {
  return <div className="account">
    <div className="avatar">{account.id ? <Landmark size={19}/> : <Link2 size={20}/>}</div>
    <div><b>{account.name}</b><small>{account.id ?
      (account.mode === 'live' ? broker : '模拟炒股') + '  ·  •••• ' + account.tail : '使用当前登录的模拟账户'}</small></div>
  </div>
}

function Workspace() {
  const { message, modal } = App.useApp()
  const [form] = Form.useForm()
  const [saved, save] = useState(null)
  const [mode, setMode] = useState('simulation')
  const [key, select] = useState('')
  const [busy, work] = useState('')
  const [adding, setAdding] = useState(false)
  const [manual, setManual] = useState(false)
  const [connected, setConnected] = useState(false)
  const [docked, setDocked] = useState(false)
  const [moving, setMoving] = useState(false)
  const [starting, setStarting] = useState(true)
  const [embedded, setEmbedded] = useState(false)
  const [status, setStatus] = useState(null)
  const live = mode === 'live'
  const accounts = (saved?.accounts || []).filter(a => a.mode === mode)
  if (!live) accounts.unshift(follow)
  const target = accounts.find(a => a.id === key)
  const dirty = saved && (mode !== saved.mode || key !== (saved.account_ids[mode] || ''))
  const locked = !saved || !!busy
  const managed = saved?.env_accounts
  const canRemove = !managed && target?.id && !Object.values(saved.account_ids).includes(key)

  function choose(next, id = saved?.account_ids[next] || '') {
    setMode(next); select(id); setStatus(null)
  }
  async function changeLayout() {
    if (moving) return
    setMoving(true)
    try {
      await call(docked ? 'undock' : 'dock')
      setConnected(false)
      setDocked(!docked)
    } catch (e) {
      message.warning(e.message)
    } finally { setMoving(false) }
  }
  async function request(action, extra = {}) {
    if (busy) return
    work(action)
    try {
      const data = await call(action, { mode, id: key, before: saved, ...extra })
      if (action === 'read') {
        if (adding) form.setFieldsValue({tail: data.tail})
        else {
          const ok = !target?.id || data.tail === target.tail
          const when = new Date().toTimeString().slice(0,5)
          setStatus({ok, text: when + '  ·  同花顺尾号 ' + data.tail + (ok ? '，已核对' : '，与选择不符')})
        }
        return
      }
      save(data)
      if (action === 'add') {
        setAdding(false)
        choose(mode, data.accounts.at(-1).id)
        message.success('账户已添加，应用设置后生效')
      } else if (action === 'remove') {
        choose(mode, data.account_ids[mode] || '')
        message.success('已从本机移除')
      } else {
        choose(data.mode, data.account_ids[data.mode] || '')
        if (action === 'apply') message.success('已更新配置，下次交易会话生效')
      }
    } catch (err) {
      if (action === 'load') save(null)
      if (action === 'read' && !adding) setStatus({ok:false, text:err.message})
      else message.error(err.message || '操作未完成，请重试')
    } finally { work('') }
  }
  async function start() {
    setStarting(true)
    try {
      const runtime = await call('runtime')
      setEmbedded(runtime.embedded)
      await call('startup')
      if (!runtime.embedded) await changeLayout()
    } catch (e) {
      message.warning(e.message)
    } finally { setStarting(false) }
  }
  useEffect(() => { request('load'); start() }, [])
  function apply() {
    if (!live) return request('apply')
    modal.confirm({
      title: '确认切换到实盘交易？', centered: true,
      content: <div><p>{saved.broker} · {target.name} · 尾号 {target.tail}</p>
        设置本身不会下单。之后的策略买卖可能使用真实资金。实盘流程尚未在平安证券页面验证，请先核对登录账户。</div>,
      okText: '确认启用实盘', okButtonProps: {danger: true}, cancelText: '取消',
      onOk: () => request('apply', {confirm_live: true}),
    })
  }
  function remove() {
    modal.confirm({ title:'移除账户「' + target.name + '」？', content:'只移除本机记录，不会注销证券账户。',
      okText:'移除', okButtonProps:{danger:true}, onOk:() => request('remove') })
  }
  function add() {
    form.resetFields()
    setAdding(true)
  }

  return <>
    <nav className={docked ? 'compact' : ''}>
      <div className="brand"><span className="mark"><i/><i/><i/></span>Blue Trader</div>
      {!docked && <span className="title">交易工作台</span>}
      <div className="right">
        {docked ? <Button icon={<MonitorPlay size={15}/>} loading={moving} onClick={changeLayout}>返回投屏</Button> :
          <span className={'connection' + (connected ? ' on' : '')}><i/>{starting ? '启动中' : connected ? (embedded ? '模拟器已连接' : '同花顺已连接') : '未连接'}</span>}
        <Tooltip title="重新加载配置"><Button type="text" aria-label="刷新配置" disabled={!!busy}
          icon={<RefreshCw size={16}/>} onClick={() => request('load')}/></Tooltip>
        <Popover placement="bottomRight" trigger="click" title="使用说明" content={<div className="guide">
          <p>1. {embedded ? '开启手动操作后，可在 Android 窗口中使用屏幕键盘登录。' : '选择「原窗并排」直接在 BlueStacks 登录和操作。'}</p>
          <p>2. 在左侧选择交易环境和账户。{managed && '账户列表由 BLUE_TRADER_ACCOUNTS 提供。'}实盘仅支持平安证券，请停在人民币 A 股持仓页。</p>
          <p>3. 核对尾号后应用设置。尾号不能唯一识别账户，交易前请确认登录身份。</p>
          <p>画面仅在本机显示。手动操作始终作用于右侧账户，左侧设置只控制策略。</p>
        </div>}>
          <Button type="text" aria-label="帮助" icon={<CircleHelp size={18}/>}/>
        </Popover>
      </div>
    </nav>
    <main className={docked ? 'compact' : ''}>
      <div className="left">
        <Summary saved={saved}/>
        <section className="settings">
          <header><Settings2 size={19}/><h2>交易设置</h2>
            {dirty && <Button type="link" size="small" onClick={() => choose(saved.mode)} disabled={locked}>还原</Button>}
          </header>
          <div className="settingsBody">
            <div>
              <label>交易环境</label>
              <Segmented block value={mode} onChange={choose} disabled={locked} className={live ? 'risk' : ''}
                options={[{value:'simulation', label:'模拟交易', icon:<FlaskConical size={16}/>},
                  {value:'live', label:'实盘交易', icon:<Landmark size={16}/>}]} />
            </div>
            <div>
              <label>证券账户 {managed
                ? <Tooltip title="账户来自 BLUE_TRADER_ACCOUNTS。修改 .env 后刷新，修改系统环境变量后重新启动工作台。">
                    <small className="accountSource">环境变量配置</small>
                  </Tooltip>
                : <Button type="link" size="small" icon={<Plus size={15}/>} onClick={add} disabled={locked}>添加账户</Button>}</label>
              <div className="selectRow">
                {accounts.length ? <Select aria-label="证券账户" disabled={locked} value={target?.id}
                  placeholder="请选择账户" onChange={id => choose(mode, id)} suffixIcon={<ChevronDown size={16}/>}
                  options={accounts.map(a => ({value:a.id, label:<Account account={a} broker={saved?.broker}/>}))} />
                  : managed ? <div className="empty">环境变量中未配置实盘账户</div>
                  : <button className="empty" onClick={add} disabled={locked}><Plus size={17}/>添加平安证券账户</button>}
                {canRemove && <Tooltip title="从本机移除"><Button aria-label="移除账户" icon={<Trash2 size={16}/>} disabled={locked} onClick={remove}/></Tooltip>}
              </div>
            </div>
            <div className="verify">
              <div><strong>{status?.ok ? <BadgeCheck size={16}/> : <Fingerprint size={16}/>}账户核对</strong>
                <small className={status ? (status.ok ? 'ok' : 'warn') : ''}>
                  {status?.text || (live ? '请登录平安证券并打开 A 股持仓页' : '请打开同花顺模拟练习区或持仓页')}
                </small>
              </div>
              <Button icon={<ScanLine size={15}/>} loading={busy==='read'} disabled={locked || !target} onClick={() => request('read')}>核对尾号</Button>
            </div>
          </div>
          <footer>
            <span><ShieldCheck size={15}/>{!saved ? '等待加载配置' : dirty ? '仅影响新会话，不会下单' : '已与本机配置同步'}</span>
            <Button type="primary" size="large" danger={live} icon={dirty || !saved ? null : <Check size={16}/>}
              disabled={locked || !dirty || !target} loading={busy==='apply'} onClick={apply}>
              {dirty || !saved ? '应用设置' : '已应用'}
            </Button>
          </footer>
        </section>
      </div>
      {!docked && (starting
        ? <section className="viewer startup"><Spin size="large"/>正在启动模拟器和同花顺…</section>
        : <Mirror {...{manual, setManual, setConnected, changeLayout, moving, start, embedded}}/>)}
    </main>
    <Modal open={adding} title={live ? '添加平安证券账户' : '添加模拟账户'} width={440} centered
      onCancel={() => setAdding(false)} closable={!busy} maskClosable={false} cancelButtonProps={{disabled:!!busy}}
      onOk={() => form.submit()} okText="添加并选中" confirmLoading={busy==='add'} okButtonProps={{disabled:!!busy}}>
      <Form layout="vertical" form={form} requiredMark={false} onFinish={values => request('add',values)}>
        <Form.Item name="name" label="账户别名" rules={[{required:true, whitespace:true, message:'请输入账户别名'}]}>
          <Input maxLength={24} placeholder="例如，常用账户" autoComplete="off"/>
        </Form.Item>
        <div className="tail">
          <Form.Item name="tail" label="账户尾号" rules={[{pattern:/^[0-9]{4}$/, required:true, message:'请输入末四位数字'}]}>
            <Input maxLength={4} inputMode="numeric" placeholder="末四位数字" autoComplete="off"/>
          </Form.Item>
          <Button onClick={() => request('read')} loading={busy==='read'} disabled={!!busy}>从同花顺读取</Button>
        </div>
        <p className="privacy">仅在本机保存别名和尾号，请勿填写完整账号、密码或验证码。</p>
      </Form>
    </Modal>
  </>
}

createRoot(document.getElementById('root')).render(
  <ConfigProvider locale={zhCN} theme={{token:{ colorPrimary:'#265eea', colorText:'#14243c', borderRadius:9,
    fontFamily:'-apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif', controlHeight:36, colorBorder:'#dce3ee' }}}>
    <App><Workspace/></App>
  </ConfigProvider>
)
