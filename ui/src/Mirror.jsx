import React, { useEffect, useRef, useState } from 'react'
import { App, Button, Switch, Tooltip } from 'antd'
import { ArrowUpRight, ArrowLeft, ChartNoAxesCombined, House, Columns2, EyeOff, Hand, Keyboard as KeyboardIcon, Maximize, Minimize, Pause, Play, Smartphone, Unplug } from 'lucide-react'
import { call, position } from './bridge'
import Keyboard from './Keyboard'

function Tool({ label, icon, onClick }) {
  return <Tooltip title={label}><Button aria-label={label} type="text" icon={icon} onClick={onClick} /></Tooltip>
}

export default function Mirror({ setConnected, manual, setManual, changeLayout, moving, start, embedded }) {
  const { modal, message } = App.useApp()
  const [paused, pause] = useState(false)
  const [large, enlarge] = useState(false)
  const [status, setStatus] = useState('正在连接同花顺…')
  const canvas = useRef(null)
  const keyboard = useRef(null)
  const [typing, setTyping] = useState(false)
  const frame = useRef(null)
  const press = useRef(null)
  const sending = useRef(false)
  const lastAction = useRef(0)
  const refresh = useRef(null)
  const [hidden, setHidden] = useState(document.hidden)

  useEffect(() => {
    const cancelGesture = () => { press.current = null; keyboard.current?.cancel() }
    const key = e => { if (e.key === 'Escape' && !e.isComposing) { cancelGesture(); enlarge(false) } }
    const outside = e => { if (e.target !== canvas.current) keyboard.current?.cancel() }
    const visibility = () => {
      if (document.hidden) cancelGesture()
      setHidden(document.hidden)
    }
    document.addEventListener('visibilitychange', visibility)
    document.addEventListener('pointerdown', outside, true)
    window.addEventListener('blur', cancelGesture)
    window.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('visibilitychange', visibility)
      document.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('blur', cancelGesture)
      window.removeEventListener('keydown', key)
    }
  }, [])
  useEffect(() => {
    let stopped = false, timer, activeUntil = 0
    function reset(text) {
      keyboard.current?.cancel()
      frame.current = press.current = null
      canvas.current.width = 1
      setConnected(false)
      setStatus(text)
    }
    async function tick() {
      if (stopped) return
      timer = null
      const started = performance.now()
      let delay = 75
      try {
        const { png, ...next } = await call('frame')
        if (stopped) return
        const image = new Image()
        image.src = 'data:image/png;base64,' + png
        await image.decode()
        if (stopped) return
        if (started > lastAction.current && !sending.current) {
          const c = canvas.current
          if (c.width !== next.width || c.height !== next.height) {
            c.width = next.width
            c.height = next.height
          }
          c.getContext('2d').drawImage(image, 0, 0)
          frame.current = next
          keyboard.current?.refreshed(next.window)
          setStatus('')
          setConnected(true)
        }
        if (embedded) {
          const interval = performance.now() < activeUntil ? 1000 / 30 : 1000 / 3
          delay = Math.max(0, interval - (performance.now() - started))
        }
      } catch (e) {
        if (stopped) return
        reset(e.message || '无法读取画面')
        delay = 1400
        if (e.message?.includes('连接')) await call('connect').catch(() => {})
      }
      if (!stopped) timer = setTimeout(tick, delay)
    }
    reset(paused || hidden ? '画面已隐藏' : '正在连接同花顺…')
    if (paused || hidden) return
    if (embedded) refresh.current = () => {
      activeUntil = performance.now() + 2000
      // 正在取帧时只延长活跃期，避免多个请求堆积。
      if (timer != null) {
        clearTimeout(timer)
        tick()
      }
    }
    call('connect').catch(() => {}).then(tick)
    return () => { stopped = true; clearTimeout(timer); refresh.current = null }
  }, [paused, hidden])

  function activate(on) {
    if (!on) { keyboard.current?.cancel(); press.current = null; setManual(false); return }
    modal.confirm({
      title: '直接操作同花顺？', centered: true,
      content: '触控和键盘输入会送到右侧设备。即使左侧选择模拟交易，手动操作也可能产生实盘委托。密码和验证码请使用屏幕键盘。',
      okText: '开启手动操作', cancelText: '取消',
      onOk: () => { if (frame.current) setManual(true) },
    })
  }
  function down(e) {
    keyboard.current?.cancel()
    if (!manual || !frame.current || sending.current || e.button !== 0 || !e.isPrimary) return
    e.currentTarget.setPointerCapture(e.pointerId)
    press.current = { x: e.clientX, y: e.clientY, frame: frame.current, rect: e.currentTarget.getBoundingClientRect() }
  }
  async function up(e) {
    const p = press.current
    press.current = null
    if (!p || !manual || !e.isPrimary || sending.current || !frame.current) return
    const rect = e.currentTarget.getBoundingClientRect()
    if (p.frame.window !== frame.current.window || p.frame.width !== frame.current.width ||
        p.frame.height !== frame.current.height || p.rect.width !== rect.width || p.rect.height !== rect.height ||
        p.rect.left !== rect.left || p.rect.top !== rect.top) return
    const a = position(p.rect, p.frame, p.x, p.y)
    const b = position(rect, p.frame, e.clientX, e.clientY)
    if (!a || !b) return
    const points = Math.hypot(e.clientX - p.x, e.clientY - p.y) < 5 ? a : [...a, ...b]
    if (points.length === 2 && document.hasFocus()) keyboard.current?.focus(p.frame.window)
    const sent = await input('gesture', { points, frame: p.frame })
    if (!sent) keyboard.current?.cancel()
  }
  async function input(action, payload) {
    if (!manual || !frame.current || sending.current) return
    sending.current = true
    frame.current = null
    try { await call(action, payload); return true }
    catch (err) { message.warning(err.message) }
    finally {
      lastAction.current = performance.now()
      sending.current = false
      refresh.current?.()
    }
  }

  return <section className={'viewer' + (large ? ' enlarged' : '') + (manual ? ' manual' : '')}>
    <header>
      <Smartphone size={18} /> <strong>{embedded ? 'Android 13' : '同花顺'}</strong><span className="platform">{embedded ? 'BlueTrader' : 'BlueStacks'}</span>
      <div className="tools">
        {embedded ? <>
          <Tooltip title="返回"><Button type="text" aria-label="返回" disabled={!manual} icon={<ArrowLeft/>} onClick={() => input('key', {key:'BACK', frame:frame.current})}/></Tooltip>
          <Tooltip title="主页"><Button type="text" aria-label="主页" disabled={!manual} icon={<House/>} onClick={() => input('key', {key:'HOME', frame:frame.current})}/></Tooltip>
          <Tool label="打开同花顺" icon={<ChartNoAxesCombined/>} onClick={start}/>
        </> : <Tooltip title="停止投屏，将工作台移到 BlueStacks 旁边，直接操作原窗口">
          <Button className="dock" type="text" icon={<Columns2/>} loading={moving} onClick={changeLayout}>原窗并排</Button>
        </Tooltip>}
        <Tool label={paused ? '恢复投屏' : '暂停并隐藏画面'} icon={paused ? <Play/> : <Pause/>} onClick={() => pause(!paused)} />
        <Tool label={large ? '退出放大' : '放大画面'} icon={large ? <Minimize/> : <Maximize/>} onClick={() => enlarge(!large)} />
        {!embedded && <Tool label="打开 BlueStacks 原窗口" icon={<ArrowUpRight/>} onClick={() => call('open')} />}
      </div>
    </header>
    <div className="stage">
      {embedded && manual && !status && <Keyboard ref={keyboard} frame={frame} onActive={setTyping}
        onInputSent={() => refresh.current?.()}/>}
      {status && <div className="offline">
        {paused ? <EyeOff size={36}/> : <Unplug size={36}/>}
        <strong>{status}</strong>
        {paused ? <Button onClick={() => pause(false)}>恢复投屏</Button> :
          <Button onClick={start}>启动同花顺</Button>}
      </div>}
      <canvas hidden={!!status} ref={canvas} onPointerDown={down} onPointerUp={up}
        onPointerCancel={() => {press.current = null}} aria-label="同花顺实时画面" />
    </div>
    <footer>
      <div className="hand">{typing && manual && !status ? <KeyboardIcon size={19}/> : <Hand size={19}/>}</div>
      <div><strong>手动操作</strong>
        <small>{manual ? (status ? '等待画面恢复' : typing ? '键盘已连接' : '手动操作已开启') : '仅观看'}</small>
      </div>
      <Switch aria-label="手动操作" checked={manual} disabled={!manual && !!status} onChange={activate} />
    </footer>
  </section>
}
